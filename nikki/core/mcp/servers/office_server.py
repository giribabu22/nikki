"""B3 Office MCP Server for Nikki.

Provides scoped read/write tools for Word (.docx), Excel (.xlsx), and PDF (.pdf)
documents inside allowed_folders, gated by files_read / files_write permissions
and returning read-back verification on writes.
"""
from __future__ import annotations

import json
import os
import re
import tempfile
import xml.etree.ElementTree as ET
import zipfile
import zlib
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from mcp.server.mcpserver import MCPServer

from nikki.agent import files as agent_files
from nikki.agent.agent_common import EXECUTABLE_EXTS, AgentError
from nikki.core import audit
from nikki.core import permissions as os_permissions

server = MCPServer("nikki-office")

ALLOW_DOCX_FALLBACK = True
ALLOW_XLSX_FALLBACK = True
ALLOW_PDF_FALLBACK = True

_WORD_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_W = f"{{{_WORD_NS}}}"
_SPREADSHEET_NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_S = f"{{{_SPREADSHEET_NS}}}"
_REL_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_R = f"{{{_REL_NS}}}"
_PKG_REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"

_BLOCKED_NAMES = frozenset({
    ".env",
    "secrets.json",
    "permissions.json",
    "id_rsa",
    "id_ed25519",
    ".npmrc",
    ".pypirc",
    ".netrc",
})


def _out(ok: bool, **payload: Any) -> str:
    data: Dict[str, Any] = {"ok": ok}
    data.update(payload)
    return json.dumps(data, ensure_ascii=False, default=str)


def _import_docx():
    import docx  # type: ignore[import-not-found]

    return docx


def _import_openpyxl():
    import openpyxl  # type: ignore[import-not-found]

    return openpyxl


def _import_pypdf():
    try:
        import pypdf  # type: ignore[import-not-found]

        return pypdf
    except ImportError:
        import PyPDF2  # type: ignore[import-not-found]

        return PyPDF2


def get_allowed_roots(folders: Optional[Iterable[str]] = None) -> List[Path]:
    """Return resolved allowed folder roots (honoring policy_file.allowed_folders)."""
    if folders is None:
        try:
            from nikki.agent import policy_file

            folders = policy_file.load().allowed_folders
        except Exception:
            folders = agent_files.DEFAULT_ALLOWED_FOLDERS
    home_dir = agent_files.home().resolve(strict=False)
    roots: List[Path] = []
    for raw in folders or agent_files.DEFAULT_ALLOWED_FOLDERS:
        name = str(raw or "").strip()
        if not name:
            continue
        p = Path(name).expanduser()
        if not p.is_absolute():
            p = home_dir / name
        resolved = p.resolve(strict=False)
        # Allow paths under mocked/real home_dir (unless inside _NEVER_FOLDERS relative to home)
        # or explicit Temp paths while blocking OS/sensitive system roots.
        try:
            rel_parts = {part.lower() for part in resolved.relative_to(home_dir).parts}
            unsafe = resolved == resolved.parent or bool(rel_parts & agent_files._NEVER_FOLDERS)
        except ValueError:
            unsafe = agent_files._is_unsafe_root(resolved, allow_temp_appdata=True)
        if not unsafe:
            roots.append(resolved)
    return roots


def _resolve_office_path(
    raw_path: str,
    *,
    must_exist: bool,
    expected_exts: Tuple[str, ...],
) -> Path:
    text = str(raw_path or "").strip()
    if not text:
        raise AgentError("no_file", "A non-empty file_path is required.")
    home_dir = agent_files.home()
    p = Path(text).expanduser()
    if not p.is_absolute():
        p = home_dir / text.replace("\\", "/").strip("/")

    roots = get_allowed_roots()
    if p.is_symlink():
        try:
            link_target = p.readlink()
            target_path = link_target if link_target.is_absolute() else (p.parent / link_target)
            target_resolved = target_path.resolve(strict=False)
        except OSError as exc:
            raise AgentError("outside_allowed_folders", f"Symlink '{p.name}' cannot be resolved safely.") from exc
        if not any(agent_files._inside(target_resolved, r) for r in roots):
            raise AgentError("outside_allowed_folders", f"Symlink '{p.name}' escapes allowed folders.")

    try:
        resolved = p.resolve(strict=must_exist)
    except (OSError, RuntimeError) as exc:
        raise AgentError("no_file", f"File not found: '{text}'.") from exc

    matched_root = next((r for r in roots if agent_files._inside(resolved, r)), None)
    if matched_root is None:
        names = ", ".join(r.name for r in roots) or "allowed folders"
        raise AgentError("outside_allowed_folders", f"Path '{text}' is outside allowed folders ({names}).")

    if any(part.lower() == ".git" for part in (*p.parts, *resolved.parts)):
        raise AgentError("protected_path", "Access to .git directories is blocked.")
    lower_name = resolved.name.lower()
    if lower_name in _BLOCKED_NAMES or lower_name.startswith(".env") or ".env." in lower_name:
        raise AgentError("secret_file", f"Refusing protected file '{resolved.name}'.")
    if resolved.suffix.lower() in EXECUTABLE_EXTS:
        raise AgentError("blocked_file_type", f"Refusing executable file '{resolved.name}'.")
    if resolved.suffix.lower() not in expected_exts:
        expected = ", ".join(expected_exts)
        raise AgentError("invalid_extension", f"Expected file extension {expected}, got '{resolved.suffix or '(none)'}'.")

    if must_exist and not resolved.is_file():
        raise AgentError("not_a_file", f"'{resolved.name}' is not a file.")
    if not must_exist and resolved.exists() and resolved.is_dir():
        raise AgentError("not_a_file", f"'{resolved.name}' is a directory, not a file.")
    return resolved


def _atomic_write_bytes(target: Path, data: bytes) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=str(target.parent), prefix=target.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
        os.replace(tmp_name, target)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def _read_docx_with_library(path: Path) -> Tuple[List[str], List[List[List[str]]]]:
    docx = _import_docx()
    doc = docx.Document(str(path))
    paragraphs = [p.text for p in doc.paragraphs if p.text]
    tables: List[List[List[str]]] = []
    for table in doc.tables:
        rows: List[List[str]] = []
        for row in table.rows:
            rows.append([cell.text for cell in row.cells])
        tables.append(rows)
    return paragraphs, tables


def _read_docx_with_zip(path: Path) -> Tuple[List[str], List[List[List[str]]]]:
    with zipfile.ZipFile(path, "r") as zf:
        if "word/document.xml" not in zf.namelist():
            raise ValueError(f"'{path.name}' is not a valid .docx archive (missing word/document.xml).")
        xml_bytes = zf.read("word/document.xml")
    root = ET.fromstring(xml_bytes)
    body = root.find(f"{_W}body")
    search_root = body if body is not None else root

    paragraphs: List[str] = []
    tables: List[List[List[str]]] = []

    for child in search_root:
        if child.tag == f"{_W}p":
            txt = "".join(t.text or "" for t in child.iter(f"{_W}t"))
            if txt:
                paragraphs.append(txt)
        elif child.tag == f"{_W}tbl":
            t_rows: List[List[str]] = []
            for tr in child.findall(f"{_W}tr"):
                cells: List[str] = []
                for tc in tr.findall(f"{_W}tc"):
                    cell_parts = [
                        "".join(t.text or "" for t in p.iter(f"{_W}t"))
                        for p in tc.findall(f"{_W}p")
                    ]
                    cells.append("\n".join(part for part in cell_parts if part))
                t_rows.append(cells)
            tables.append(t_rows)

    return paragraphs, tables


def _read_docx_data(path: Path) -> Tuple[List[str], List[List[List[str]]], str]:
    try:
        paragraphs, tables = _read_docx_with_library(path)
        return paragraphs, tables, "python-docx"
    except ImportError:
        if not ALLOW_DOCX_FALLBACK:
            raise ImportError("Missing optional dependency 'python-docx'. Install it with: pip install python-docx")
        paragraphs, tables = _read_docx_with_zip(path)
        return paragraphs, tables, "zip_fallback"


def _replace_in_paragraph_runs(paragraph: Any, replacements: Dict[str, str]) -> int:
    applied = 0
    full_text = paragraph.text or ""
    updated = full_text
    for key, val in replacements.items():
        if key and key in updated:
            applied += updated.count(key)
            updated = updated.replace(key, str(val))
    if applied > 0:
        runs = list(getattr(paragraph, "runs", []) or [])
        if runs:
            runs[0].text = updated
            for run in runs[1:]:
                run.text = ""
        else:
            paragraph.text = updated
    return applied


def _fill_docx_with_library(
    src: Path,
    dest: Path,
    replacements: Dict[str, str],
    append_paragraphs: List[str],
) -> int:
    docx = _import_docx()
    doc = docx.Document(str(src))
    applied = 0
    for p in doc.paragraphs:
        applied += _replace_in_paragraph_runs(p, replacements)
    for table in doc.tables:
        for row in table.rows:
            for cell in row.cells:
                for p in cell.paragraphs:
                    applied += _replace_in_paragraph_runs(p, replacements)
    for text in append_paragraphs:
        doc.add_paragraph(str(text))
    dest.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(dest))
    return applied


def _fill_docx_with_zip(
    src: Path,
    dest: Path,
    replacements: Dict[str, str],
    append_paragraphs: List[str],
) -> int:
    ET.register_namespace("w", _WORD_NS)
    applied = 0
    with zipfile.ZipFile(src, "r") as zin:
        if "word/document.xml" not in zin.namelist():
            raise ValueError(f"'{src.name}' is not a valid .docx archive (missing word/document.xml).")
        entries = {name: zin.read(name) for name in zin.namelist()}

    root = ET.fromstring(entries["word/document.xml"])
    for p in root.iter(f"{_W}p"):
        t_elems = list(p.iter(f"{_W}t"))
        if not t_elems:
            continue
        full = "".join(el.text or "" for el in t_elems)
        updated = full
        p_applied = 0
        for key, val in replacements.items():
            if key and key in updated:
                p_applied += updated.count(key)
                updated = updated.replace(key, str(val))
        if p_applied > 0:
            applied += p_applied
            t_elems[0].text = updated
            for el in t_elems[1:]:
                el.text = ""

    if append_paragraphs:
        body = root.find(f"{_W}body")
        if body is None:
            body = ET.SubElement(root, f"{_W}body")
        for text in append_paragraphs:
            p_el = ET.Element(f"{_W}p")
            r_el = ET.SubElement(p_el, f"{_W}r")
            t_el = ET.SubElement(r_el, f"{_W}t")
            t_el.text = str(text)
            body.append(p_el)

    entries["word/document.xml"] = ET.tostring(root, encoding="utf-8", xml_declaration=True)

    import io

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zout:
        for name, data in entries.items():
            zout.writestr(name, data)
    _atomic_write_bytes(dest, buf.getvalue())
    return applied


@server.tool()
def read_docx(file_path: str, max_chars: int = 20000) -> str:
    """Read paragraphs and tables from a Word (.docx) document inside allowed_folders."""
    if not os_permissions.is_granted("files_read"):
        return _out(False, error="Blocked: files_read permission is disabled in Nikki permissions.")
    try:
        path = _resolve_office_path(file_path, must_exist=True, expected_exts=(".docx",))
        paragraphs, tables, backend = _read_docx_data(path)
    except Exception as exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("core.mcp.servers.office_server:341", exc)
        return _out(False, error=str(exc))

    parts = list(paragraphs)
    for table in tables:
        for row in table:
            parts.append(" | ".join(row))
    full_text = "\n".join(parts)
    cap = max(500, min(int(max_chars or 20000), 100000))
    truncated = len(full_text) > cap
    text_out = full_text[:cap].rstrip() + ("\n[truncated]" if truncated else "")
    audit.record("mcp", "read_docx", actor="nikki", risk="read_only", args={"path": str(path)}, outcome="ok")
    return _out(
        True,
        path=str(path),
        paragraphs=paragraphs,
        tables=tables,
        text=text_out,
        char_count=len(full_text),
        truncated=truncated,
        backend=backend,
    )


@server.tool()
def fill_docx(
    file_path: str,
    replacements: Optional[Dict[str, str]] = None,
    output_path: str = "",
    append_paragraphs: Optional[List[str]] = None,
) -> str:
    """Fill placeholders or append paragraphs in a Word (.docx) document and verify via read-back."""
    if not os_permissions.is_granted("files_write"):
        return _out(False, error="Blocked: files_write permission is disabled in Nikki permissions.")

    if isinstance(replacements, str):
        try:
            replacements = json.loads(replacements)
        except ValueError as exc:
            return _out(False, error=f"Invalid replacements JSON: {exc}")
    rep_map: Dict[str, str] = {str(k): str(v) for k, v in (replacements or {}).items()}
    appends: List[str] = [str(p) for p in (append_paragraphs or [])]

    try:
        src = _resolve_office_path(file_path, must_exist=True, expected_exts=(".docx",))
        dest = _resolve_office_path(output_path, must_exist=False, expected_exts=(".docx",)) if output_path.strip() else src
        try:
            applied = _fill_docx_with_library(src, dest, rep_map, appends)
            backend = "python-docx"
        except ImportError:
            if not ALLOW_DOCX_FALLBACK:
                return _out(False, error="Missing optional dependency 'python-docx'. Install it with: pip install python-docx")
            applied = _fill_docx_with_zip(src, dest, rep_map, appends)
            backend = "zip_fallback"

        rb_paragraphs, rb_tables, _ = _read_docx_data(dest)
    except Exception as exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("core.mcp.servers.office_server:397", exc)
        return _out(False, error=str(exc))

    rb_parts = list(rb_paragraphs)
    for table in rb_tables:
        for row in table:
            rb_parts.extend(row)
    rb_text = "\n".join(rb_parts)

    verified = dest.is_file()
    if verified and applied > 0:
        for val in rep_map.values():
            if val and val not in rb_text:
                verified = False
                break
    if verified and appends:
        for item in appends:
            if item and item not in rb_text:
                verified = False
                break

    audit.record(
        "mcp",
        "fill_docx",
        actor="nikki",
        risk="reversible",
        args={"src": str(src), "dest": str(dest), "replacements": len(rep_map), "appends": len(appends)},
        outcome="ok" if verified else "verification_failed",
    )
    return _out(
        True,
        path=str(dest),
        replacements_applied=applied,
        appended_count=len(appends),
        verified=verified,
        read_back={
            "paragraph_count": len(rb_paragraphs),
            "table_count": len(rb_tables),
            "text_preview": rb_text[:500],
        },
        backend=backend,
    )


def _col_letters_to_index(col: str) -> int:
    idx = 0
    for ch in col.upper():
        if "A" <= ch <= "Z":
            idx = idx * 26 + (ord(ch) - ord("A") + 1)
    return max(0, idx - 1)


def _index_to_col_letters(idx: int) -> str:
    n = idx + 1
    chars: List[str] = []
    while n > 0:
        n, rem = divmod(n - 1, 26)
        chars.append(chr(ord("A") + rem))
    return "".join(reversed(chars))


def _cell_ref_col_index(ref: str, fallback: int) -> int:
    m = re.match(r"^([A-Za-z]+)", ref or "")
    if not m:
        return fallback
    return _col_letters_to_index(m.group(1))


def _coerce_cell_value(raw: Optional[str]) -> Any:
    if raw is None:
        return None
    if raw == "":
        return ""
    if re.fullmatch(r"-?\d+", raw):
        return int(raw)
    if re.fullmatch(r"-?\d+\.\d+", raw):
        return float(raw)
    return raw


def _read_xlsx_with_library(path: Path, sheet_name: str, max_rows: int) -> Tuple[List[str], Dict[str, List[List[Any]]], bool]:
    openpyxl = _import_openpyxl()
    wb = openpyxl.load_workbook(str(path), data_only=True, read_only=True)
    try:
        all_names = list(wb.sheetnames)
        if sheet_name:
            if sheet_name not in all_names:
                raise ValueError(f"Sheet '{sheet_name}' not found. Available sheets: {', '.join(all_names)}")
            target_names = [sheet_name]
        else:
            target_names = all_names

        sheets: Dict[str, List[List[Any]]] = {}
        truncated = False
        for sname in target_names:
            ws = wb[sname]
            rows: List[List[Any]] = []
            for i, row in enumerate(ws.iter_rows(values_only=True)):
                if i >= max_rows:
                    truncated = True
                    break
                rows.append(list(row))
            sheets[sname] = rows
        return all_names, sheets, truncated
    finally:
        wb.close()


def _read_xlsx_with_zip(path: Path, sheet_name: str, max_rows: int) -> Tuple[List[str], Dict[str, List[List[Any]]], bool]:
    with zipfile.ZipFile(path, "r") as zf:
        names = set(zf.namelist())
        if "xl/workbook.xml" not in names:
            raise ValueError(f"'{path.name}' is not a valid .xlsx archive (missing xl/workbook.xml).")

        shared_strings: List[str] = []
        if "xl/sharedStrings.xml" in names:
            ss_root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
            for si in ss_root.findall(f"{_S}si"):
                shared_strings.append("".join(t.text or "" for t in si.iter(f"{_S}t")))

        rel_targets: Dict[str, str] = {}
        if "xl/_rels/workbook.xml.rels" in names:
            rels_root = ET.fromstring(zf.read("xl/_rels/workbook.xml.rels"))
            for rel in rels_root.findall(f"{{{_PKG_REL_NS}}}Relationship"):
                rid = rel.attrib.get("Id", "")
                target = rel.attrib.get("Target", "").lstrip("/")
                if not target.startswith("xl/"):
                    target = f"xl/{target}"
                rel_targets[rid] = target

        wb_root = ET.fromstring(zf.read("xl/workbook.xml"))
        sheet_entries: List[Tuple[str, str]] = []
        for idx, sh in enumerate(wb_root.findall(f".//{_S}sheet"), start=1):
            sname = sh.attrib.get("name", f"Sheet{idx}")
            rid = sh.attrib.get(f"{_R}id", "")
            target = rel_targets.get(rid, f"xl/worksheets/sheet{idx}.xml")
            sheet_entries.append((sname, target))

        all_names = [s[0] for s in sheet_entries]
        if sheet_name:
            filtered = [s for s in sheet_entries if s[0] == sheet_name]
            if not filtered:
                raise ValueError(f"Sheet '{sheet_name}' not found. Available sheets: {', '.join(all_names)}")
            sheet_entries = filtered

        sheets: Dict[str, List[List[Any]]] = {}
        truncated = False
        for sname, target in sheet_entries:
            if target not in names:
                sheets[sname] = []
                continue
            ws_root = ET.fromstring(zf.read(target))
            rows: List[List[Any]] = []
            for row_el in ws_root.findall(f".//{_S}sheetData/{_S}row"):
                if len(rows) >= max_rows:
                    truncated = True
                    break
                row_vals: List[Any] = []
                for c_el in row_el.findall(f"{_S}c"):
                    col_idx = _cell_ref_col_index(c_el.attrib.get("r", ""), len(row_vals))
                    while len(row_vals) <= col_idx:
                        row_vals.append(None)
                    ctype = c_el.attrib.get("t", "")
                    val: Any = None
                    if ctype == "inlineStr":
                        is_el = c_el.find(f"{_S}is")
                        if is_el is not None:
                            val = "".join(t.text or "" for t in is_el.iter(f"{_S}t"))
                    else:
                        v_el = c_el.find(f"{_S}v")
                        raw_v = v_el.text if v_el is not None else None
                        if ctype == "s" and raw_v is not None:
                            s_idx = int(raw_v)
                            val = shared_strings[s_idx] if 0 <= s_idx < len(shared_strings) else ""
                        elif ctype == "b" and raw_v is not None:
                            val = raw_v == "1"
                        elif ctype == "str":
                            val = raw_v or ""
                        else:
                            val = _coerce_cell_value(raw_v)
                    row_vals[col_idx] = val
                rows.append(row_vals)
            sheets[sname] = rows
        return all_names, sheets, truncated


def _read_xlsx_data(path: Path, sheet_name: str = "", max_rows: int = 200) -> Tuple[List[str], Dict[str, List[List[Any]]], bool, str]:
    try:
        all_names, sheets, truncated = _read_xlsx_with_library(path, sheet_name, max_rows)
        return all_names, sheets, truncated, "openpyxl"
    except ImportError:
        if not ALLOW_XLSX_FALLBACK:
            raise ImportError("Missing optional dependency 'openpyxl'. Install it with: pip install openpyxl")
        all_names, sheets, truncated = _read_xlsx_with_zip(path, sheet_name, max_rows)
        return all_names, sheets, truncated, "zip_fallback"


def _write_xlsx_with_library(dest: Path, sheet_map: Dict[str, List[List[Any]]]) -> None:
    openpyxl = _import_openpyxl()
    wb = openpyxl.Workbook()
    first = True
    for sname, rows in sheet_map.items():
        if first:
            ws = wb.active
            ws.title = sname
            first = False
        else:
            ws = wb.create_sheet(title=sname)
        for row in rows:
            ws.append(list(row))
    dest.parent.mkdir(parents=True, exist_ok=True)
    wb.save(str(dest))


def _write_xlsx_with_zip(dest: Path, sheet_map: Dict[str, List[List[Any]]]) -> None:
    import io
    from xml.sax.saxutils import escape

    sheet_names = list(sheet_map.keys())

    content_types_overrides = "\n".join(
        f'  <Override PartName="/xl/worksheets/sheet{i}.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        for i in range(1, len(sheet_names) + 1)
    )
    content_types_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">\n'
        '  <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>\n'
        '  <Default Extension="xml" ContentType="application/xml"/>\n'
        '  <Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>\n'
        f"{content_types_overrides}\n"
        "</Types>"
    )

    root_rels_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">\n'
        '  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>\n'
        "</Relationships>"
    )

    wb_sheets = "\n".join(
        f'    <sheet name="{escape(sname)}" sheetId="{i}" r:id="rId{i}"/>'
        for i, sname in enumerate(sheet_names, start=1)
    )
    workbook_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">\n'
        "  <sheets>\n"
        f"{wb_sheets}\n"
        "  </sheets>\n"
        "</workbook>"
    )

    wb_rels = "\n".join(
        f'  <Relationship Id="rId{i}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet{i}.xml"/>'
        for i in range(1, len(sheet_names) + 1)
    )
    wb_rels_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">\n'
        f"{wb_rels}\n"
        "</Relationships>"
    )

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zout:
        zout.writestr("[Content_Types].xml", content_types_xml)
        zout.writestr("_rels/.rels", root_rels_xml)
        zout.writestr("xl/workbook.xml", workbook_xml)
        zout.writestr("xl/_rels/workbook.xml.rels", wb_rels_xml)

        for idx, sname in enumerate(sheet_names, start=1):
            rows_xml: List[str] = []
            for r_idx, row in enumerate(sheet_map[sname], start=1):
                cells_xml: List[str] = []
                for c_idx, val in enumerate(row):
                    if val is None:
                        continue
                    ref = f"{_index_to_col_letters(c_idx)}{r_idx}"
                    if isinstance(val, bool):
                        cells_xml.append(f'<c r="{ref}" t="b"><v>{"1" if val else "0"}</v></c>')
                    elif isinstance(val, (int, float)):
                        cells_xml.append(f'<c r="{ref}"><v>{val}</v></c>')
                    else:
                        cells_xml.append(f'<c r="{ref}" t="inlineStr"><is><t>{escape(str(val))}</t></is></c>')
                rows_xml.append(f'    <row r="{r_idx}">{"".join(cells_xml)}</row>')
            sheet_xml = (
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
                '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">\n'
                "  <sheetData>\n"
                + "\n".join(rows_xml)
                + "\n  </sheetData>\n</worksheet>"
            )
            zout.writestr(f"xl/worksheets/sheet{idx}.xml", sheet_xml)

    _atomic_write_bytes(dest, buf.getvalue())


@server.tool()
def read_xlsx(file_path: str, sheet_name: str = "", max_rows: int = 200) -> str:
    """Read sheets and rows from an Excel (.xlsx) workbook inside allowed_folders."""
    if not os_permissions.is_granted("files_read"):
        return _out(False, error="Blocked: files_read permission is disabled in Nikki permissions.")
    cap_rows = max(1, min(int(max_rows or 200), 2000))
    try:
        path = _resolve_office_path(file_path, must_exist=True, expected_exts=(".xlsx",))
        all_names, sheets, truncated, backend = _read_xlsx_data(path, sheet_name=sheet_name, max_rows=cap_rows)
    except Exception as exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("core.mcp.servers.office_server:706", exc)
        return _out(False, error=str(exc))

    row_count = sum(len(rows) for rows in sheets.values())
    audit.record("mcp", "read_xlsx", actor="nikki", risk="read_only", args={"path": str(path)}, outcome="ok")
    return _out(
        True,
        path=str(path),
        sheet_names=all_names,
        sheets=sheets,
        row_count=row_count,
        truncated=truncated,
        backend=backend,
    )


@server.tool()
def write_xlsx(file_path: str, rows: Any, sheet_name: str = "Sheet1") -> str:
    """Write rows (2D list or {sheet_name: 2D list}) to an Excel (.xlsx) file and verify via read-back."""
    if not os_permissions.is_granted("files_write"):
        return _out(False, error="Blocked: files_write permission is disabled in Nikki permissions.")

    if isinstance(rows, str):
        try:
            rows = json.loads(rows)
        except ValueError as exc:
            return _out(False, error=f"Invalid rows JSON: {exc}")

    if isinstance(rows, dict):
        sheet_map: Dict[str, List[List[Any]]] = {
            str(k): [list(r) for r in v] for k, v in rows.items()
        }
    elif isinstance(rows, list):
        target_sheet = (sheet_name or "Sheet1").strip() or "Sheet1"
        sheet_map = {target_sheet: [list(r) for r in rows]}
    else:
        return _out(False, error="rows must be a 2D list of cells or a dict mapping sheet names to 2D lists.")

    if not sheet_map:
        return _out(False, error="At least one worksheet is required.")

    try:
        dest = _resolve_office_path(file_path, must_exist=False, expected_exts=(".xlsx",))
        try:
            _write_xlsx_with_library(dest, sheet_map)
            backend = "openpyxl"
        except ImportError:
            if not ALLOW_XLSX_FALLBACK:
                return _out(False, error="Missing optional dependency 'openpyxl'. Install it with: pip install openpyxl")
            _write_xlsx_with_zip(dest, sheet_map)
            backend = "zip_fallback"

        rb_names, rb_sheets, _, _ = _read_xlsx_data(dest, max_rows=2000)
    except Exception as exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("core.mcp.servers.office_server:759", exc)
        return _out(False, error=str(exc))

    expected_rows = sum(len(v) for v in sheet_map.values())
    rb_rows = sum(len(v) for v in rb_sheets.values())
    verified = (
        dest.is_file()
        and all(name in rb_names for name in sheet_map)
        and all(len(rb_sheets.get(name, [])) == len(data) for name, data in sheet_map.items())
    )

    audit.record(
        "mcp",
        "write_xlsx",
        actor="nikki",
        risk="reversible",
        args={"path": str(dest), "sheets": list(sheet_map.keys()), "rows": expected_rows},
        outcome="ok" if verified else "verification_failed",
    )
    return _out(
        True,
        path=str(dest),
        sheet_names=list(sheet_map.keys()),
        rows_written=expected_rows,
        verified=verified,
        read_back={
            "sheet_names": rb_names,
            "row_count": rb_rows,
            "sheets_preview": {k: v[:5] for k, v in rb_sheets.items()},
        },
        backend=backend,
    )


def _decode_pdf_literal(raw: bytes) -> str:
    text = raw.decode("latin-1", errors="replace")
    return (
        text.replace(r"\(", "(")
        .replace(r"\)", ")")
        .replace(r"\\", "\\")
        .replace(r"\n", "\n")
        .replace(r"\r", "\r")
        .replace(r"\t", "\t")
    )


def _extract_pdf_text_fallback(raw_bytes: bytes, max_pages: int) -> List[Dict[str, Any]]:
    if not raw_bytes.lstrip().startswith(b"%PDF-"):
        raise ValueError("File does not have a valid %PDF- header.")

    streams: List[bytes] = []
    for match in re.finditer(rb"stream\r?\n(.*?)\r?\nendstream", raw_bytes, flags=re.DOTALL):
        payload = match.group(1)
        try:
            streams.append(zlib.decompress(payload))
        except zlib.error:
            streams.append(payload)
    if not streams:
        streams = [raw_bytes]

    chunks: List[str] = []
    for stream_data in streams:
        for bt_block in re.findall(rb"BT(.*?)ET", stream_data, flags=re.DOTALL):
            for tj_arr in re.findall(rb"\[(.*?)\]\s*TJ", bt_block, flags=re.DOTALL):
                parts = re.findall(rb"\(((?:\\.|[^\\)])*)\)", tj_arr)
                if parts:
                    chunks.append("".join(_decode_pdf_literal(p) for p in parts))
            for tj in re.findall(rb"\(((?:\\.|[^\\)])*)\)\s*Tj", bt_block):
                chunks.append(_decode_pdf_literal(tj))

    joined = "\n".join(c.strip() for c in chunks if c.strip())
    if not joined:
        raise ImportError(
            "Missing optional dependency 'pypdf' (and fallback could not decode text from this PDF). "
            "Install it with: pip install pypdf"
        )
    return [{"page": 1, "text": joined}][:max_pages]


@server.tool()
def read_pdf(file_path: str, max_pages: int = 25, max_chars: int = 20000) -> str:
    """Read text pages from a PDF (.pdf) file inside allowed_folders."""
    if not os_permissions.is_granted("files_read"):
        return _out(False, error="Blocked: files_read permission is disabled in Nikki permissions.")
    cap_pages = max(1, min(int(max_pages or 25), 200))
    cap_chars = max(500, min(int(max_chars or 20000), 100000))

    try:
        path = _resolve_office_path(file_path, must_exist=True, expected_exts=(".pdf",))
        try:
            pypdf = _import_pypdf()
            reader = pypdf.PdfReader(str(path))
            total_pages = len(reader.pages)
            pages: List[Dict[str, Any]] = []
            for idx, page in enumerate(reader.pages[:cap_pages], start=1):
                pages.append({"page": idx, "text": (page.extract_text() or "").strip()})
            backend = getattr(pypdf, "__name__", "pypdf")
        except ImportError:
            if not ALLOW_PDF_FALLBACK:
                return _out(False, error="Missing optional dependency 'pypdf'. Install it with: pip install pypdf")
            pages = _extract_pdf_text_fallback(path.read_bytes(), cap_pages)
            total_pages = len(pages)
            backend = "pure_python_fallback"
    except Exception as exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("core.mcp.servers.office_server:862", exc)
        return _out(False, error=str(exc))

    full_text = "\n\n".join(f"[Page {p['page']}]\n{p['text']}" if p["text"] else f"[Page {p['page']}]" for p in pages)
    truncated = len(full_text) > cap_chars or total_pages > cap_pages
    text_out = full_text[:cap_chars].rstrip() + ("\n[truncated]" if len(full_text) > cap_chars else "")

    audit.record("mcp", "read_pdf", actor="nikki", risk="read_only", args={"path": str(path)}, outcome="ok")
    return _out(
        True,
        path=str(path),
        page_count=total_pages,
        pages=pages,
        text=text_out,
        char_count=len(full_text),
        truncated=truncated,
        backend=backend,
    )


if __name__ == "__main__":
    server.run("stdio")

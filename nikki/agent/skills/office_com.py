"""Optional guarded pywin32 COM helper for formula recalc & already-open Office edits (Phase 5C).

Zero hard dependency: `win32com.client` and `pythoncom` are imported lazily so
Linux, macOS, and slim Windows installs without pywin32 keep running normally
with pure-stdlib `office_skills.py`.

Safety invariants:
- Never use COM when zero-dependency `office_skills.py` can build/verify a file on disk.
- Always set `DisplayAlerts = False` and disable macros (`AutomationSecurity = 3`) on headless Excel.
- Always execute COM calls on a daemon worker thread with a strict timeout and
  `CoInitialize()` / `CoUninitialize()` inside `try/finally`.
- Always close workbooks and call `.Quit()` inside `try/finally` for headless instances
  created by this helper — never call `.Quit()` on an already-open user Office instance.
- Never allow secret-bearing payloads or paths outside allowed editable folders.
"""
from __future__ import annotations

import os
import queue
import signal
import sys
import threading
from typing import Any, Callable, Mapping, Optional, Sequence

from nikki.agent.skills import office_skills
from nikki.agent.workflow_store import args_contain_secret, contains_secret

DEFAULT_TIMEOUT_S = 20.0
MAX_READ_ROWS = 200
MAX_READ_COLS = 50
MAX_READ_CHARS = 8000
_MSO_AUTOMATION_SECURITY_FORCE_DISABLE = 3


class COMUnavailableError(RuntimeError):
    """Raised when optional pywin32 COM automation is not installed or unavailable."""


class COMTimeoutError(TimeoutError):
    """Raised when a guarded COM call exceeds its hard deadline."""


def _load_com() -> tuple[Any, Any, Any]:
    """Lazily import (pythoncom, win32com.client, win32process_or_None)."""
    if sys.platform != "win32":
        raise COMUnavailableError(
            "Optional pywin32 COM helper is only available on Windows; use zero-dep office_skills tools instead."
        )
    try:
        import pythoncom  # type: ignore[import-not-found]
        import win32com.client  # type: ignore[import-not-found]
    except Exception as exc:
        raise COMUnavailableError(
            f"Optional pywin32 COM helper is unavailable ({exc}); use zero-dep office_skills tools instead."
        ) from exc
    try:
        import win32process  # type: ignore[import-not-found]
    except Exception:
        win32process = None
    return pythoncom, win32com.client, win32process


def com_available() -> bool:
    """Return True if optional pywin32 COM dependencies can be imported on Windows."""
    try:
        _load_com()
        return True
    except COMUnavailableError:
        return False


def _pid_for_app(app: Any, win32process: Any) -> int:
    if win32process is None:
        return 0
    try:
        hwnd = int(getattr(app, "Hwnd", 0) or 0)
        if hwnd <= 0:
            return 0
        _tid, pid = win32process.GetWindowThreadProcessId(hwnd)
        return int(pid or 0)
    except Exception:
        return 0


def _terminate_owned_pid(pid: int) -> None:
    if pid <= 0 or pid == os.getpid():
        return
    try:
        os.kill(pid, signal.SIGTERM)
    except Exception:
        pass


def _run_with_timeout(
    fn: Callable[[Any, Any, Any, list[int]], dict[str, Any]],
    *,
    timeout_s: float = DEFAULT_TIMEOUT_S,
    loader: Callable[[], tuple[Any, Any, Any]] = _load_com,
) -> dict[str, Any]:
    """Run a COM operation inside an apartment-initialized daemon thread with a hard timeout."""
    limit = max(0.5, float(timeout_s or DEFAULT_TIMEOUT_S))
    pythoncom, win32client, win32process = loader()
    out: queue.Queue[tuple[bool, Any]] = queue.Queue(maxsize=1)
    owned_pids: list[int] = []

    def _worker() -> None:
        initialized = False
        try:
            pythoncom.CoInitialize()
            initialized = True
            result = fn(pythoncom, win32client, win32process, owned_pids)
            out.put((True, result))
        except BaseException as exc:
            out.put((False, exc))
        finally:
            if initialized:
                try:
                    pythoncom.CoUninitialize()
                except Exception:
                    pass

    thread = threading.Thread(target=_worker, name="nikki-office-com", daemon=True)
    thread.start()
    thread.join(timeout=limit)
    if thread.is_alive():
        for pid in list(owned_pids):
            _terminate_owned_pid(pid)
        raise COMTimeoutError(
            f"Office COM operation exceeded {limit:.1f}s timeout and was aborted."
        )
    ok, payload = out.get_nowait()
    if not ok:
        raise payload
    return payload


def _extract_matrix(raw_values: Any) -> list[list[str]]:
    if raw_values is None:
        return []
    if not isinstance(raw_values, tuple):
        return [["" if raw_values is None else str(raw_values)]]
    if raw_values and not isinstance(raw_values[0], tuple):
        return [["" if v is None else str(v) for v in raw_values[:MAX_READ_COLS]]]
    rows: list[list[str]] = []
    for r in raw_values[:MAX_READ_ROWS]:
        rows.append(["" if v is None else str(v) for v in r[:MAX_READ_COLS]])
    return rows


def _pick_named_item(collection: Any, wanted: str, default_item: Any) -> Any:
    target = str(wanted or "").strip().lower()
    if not target:
        return default_item
    count = int(getattr(collection, "Count", 0) or 0)
    for idx in range(1, count + 1):
        item = collection.Item(idx)
        name = str(getattr(item, "Name", "") or "").strip().lower()
        if target in name:
            return item
    raise ValueError(f"Could not find open Office item matching {wanted!r}.")


def _write_rows_to_sheet(
    sheet: Any,
    rows: Sequence[Sequence[Any]],
    *,
    start_cell: str = "A1",
    allow_formulas: bool = False,
) -> str:
    row_list = [list(r) for r in (rows or ())]
    if not row_list or all(not r for r in row_list):
        raise ValueError("rows must be a non-empty 2D table.")
    if args_contain_secret({"rows": row_list}):
        raise ValueError("Refused writing secret-like data via Office COM.")
    top_left, bottom_right = office_skills.normalize_range_ref(start_cell or "A1", row_list)
    max_cols = max(len(r) for r in row_list)
    sanitized: list[tuple[Any, ...]] = []
    for row in row_list:
        padded: list[Any] = []
        for c in range(max_cols):
            val = row[c] if c < len(row) else ""
            if isinstance(val, (int, float, bool)) or val is None:
                padded.append("" if val is None else val)
            else:
                padded.append(office_skills.sanitize_cell(val, allow_formulas=allow_formulas))
        sanitized.append(tuple(padded))
    rng_addr = top_left if top_left == bottom_right else f"{top_left}:{bottom_right}"
    rng = sheet.Range(rng_addr)
    rng.Value = sanitized[0][0] if len(sanitized) == 1 and max_cols == 1 else tuple(sanitized)
    return rng_addr


def excel_recalc_workbook(
    path: str,
    *,
    sheet_name: str = "",
    cell_range: str = "",
    save: bool = True,
    timeout_s: float = DEFAULT_TIMEOUT_S,
    loader: Callable[[], tuple[Any, Any, Any]] = _load_com,
) -> dict[str, Any]:
    """Recalculate formulas in an `.xlsx` workbook via headless COM and optionally read cached values."""
    from nikki.agent import files

    target = files._resolve_editable(path, must_exist=True)
    if target.suffix.lower() not in (".xlsx", ".xlsm", ".xls", ".ods"):
        raise ValueError(f"Unsupported spreadsheet extension: {target.suffix!r}")

    def _op(_pythoncom: Any, win32client: Any, win32process: Any, owned_pids: list[int]) -> dict[str, Any]:
        app = None
        wb = None
        owned_pid = 0
        try:
            app = win32client.DispatchEx("Excel.Application")
            owned_pid = _pid_for_app(app, win32process)
            if owned_pid:
                owned_pids.append(owned_pid)
            app.Visible = False
            app.DisplayAlerts = False
            try:
                app.AskToUpdateLinks = False
            except Exception:
                pass
            try:
                app.AutomationSecurity = _MSO_AUTOMATION_SECURITY_FORCE_DISABLE
            except Exception:
                pass
            wb = app.Workbooks.Open(str(target), UpdateLinks=0, ReadOnly=not save)
            app.CalculateFull()
            ws = _pick_named_item(wb.Worksheets, sheet_name, wb.ActiveSheet)
            target_range = cell_range.strip() if cell_range else ""
            if target_range:
                values = _extract_matrix(ws.Range(target_range).Value)
            else:
                values = _extract_matrix(ws.UsedRange.Value)
            if save:
                wb.Save()
            return {
                "verified": True,
                "mode": "com_recalc",
                "path": str(target),
                "file": target.name,
                "sheet": str(getattr(ws, "Name", "") or ""),
                "saved": bool(save),
                "values": values,
                "rows": len(values),
            }
        finally:
            if wb is not None:
                try:
                    wb.Close(SaveChanges=False)
                except Exception:
                    pass
            if app is not None:
                try:
                    app.DisplayAlerts = False
                except Exception:
                    pass
                try:
                    app.Quit()
                except Exception:
                    pass
            if owned_pid and owned_pid in owned_pids:
                owned_pids.remove(owned_pid)

    return _run_with_timeout(_op, timeout_s=timeout_s, loader=loader)


def excel_edit_open_workbook(
    *,
    action: str = "write_cells",
    rows: Optional[Sequence[Sequence[Any]]] = None,
    sheet_name: str = "",
    start_cell: str = "A1",
    cell_range: str = "",
    workbook_name: str = "",
    allow_formulas: bool = False,
    recalc: bool = True,
    save: bool = False,
    timeout_s: float = DEFAULT_TIMEOUT_S,
    loader: Callable[[], tuple[Any, Any, Any]] = _load_com,
) -> dict[str, Any]:
    """Read or edit an already-open Excel workbook via COM without spawning or quitting Excel."""
    act = str(action or "").strip().lower()
    if act not in ("write_cells", "read_cells"):
        raise ValueError(f"Unsupported Excel COM action: {action!r}")

    def _op(_pythoncom: Any, win32client: Any, _win32process: Any, _owned_pids: list[int]) -> dict[str, Any]:
        app = win32client.GetActiveObject("Excel.Application")
        prev_alerts = getattr(app, "DisplayAlerts", True)
        try:
            app.DisplayAlerts = False
            wb = _pick_named_item(app.Workbooks, workbook_name, app.ActiveWorkbook)
            if wb is None:
                raise ValueError("No active workbook is open in Excel.")
            ws = _pick_named_item(wb.Worksheets, sheet_name, wb.ActiveSheet)
            written_range = ""
            if act == "write_cells":
                written_range = _write_rows_to_sheet(
                    ws,
                    rows or (),
                    start_cell=start_cell or "A1",
                    allow_formulas=allow_formulas,
                )
                if recalc:
                    try:
                        ws.Calculate()
                    except Exception:
                        app.CalculateFull()
                if save:
                    wb.Save()
                read_addr = cell_range.strip() or written_range
            else:
                read_addr = cell_range.strip()
            values = _extract_matrix(ws.Range(read_addr).Value if read_addr else ws.UsedRange.Value)
            return {
                "verified": True,
                "mode": "com_open_excel",
                "action": act,
                "workbook": str(getattr(wb, "Name", "") or ""),
                "sheet": str(getattr(ws, "Name", "") or ""),
                "range": read_addr,
                "saved": bool(save and act == "write_cells"),
                "values": values,
                "rows": len(values),
            }
        finally:
            try:
                app.DisplayAlerts = prev_alerts
            except Exception:
                pass

    return _run_with_timeout(_op, timeout_s=timeout_s, loader=loader)


def word_edit_open_document(
    *,
    action: str = "append_text",
    text: str = "",
    find_text: str = "",
    replace_text: str = "",
    document_name: str = "",
    save: bool = False,
    timeout_s: float = DEFAULT_TIMEOUT_S,
    loader: Callable[[], tuple[Any, Any, Any]] = _load_com,
) -> dict[str, Any]:
    """Read or edit an already-open Word document via COM without quitting Word."""
    act = str(action or "").strip().lower()
    if act not in ("append_text", "replace_text", "read_text"):
        raise ValueError(f"Unsupported Word COM action: {action!r}")
    if act == "append_text" and contains_secret(text):
        raise ValueError("Refused writing secret-like text into Word.")
    if act == "replace_text" and (contains_secret(find_text) or contains_secret(replace_text)):
        raise ValueError("Refused secret-like text in Word replace.")

    def _op(_pythoncom: Any, win32client: Any, _win32process: Any, _owned_pids: list[int]) -> dict[str, Any]:
        app = win32client.GetActiveObject("Word.Application")
        prev_alerts = getattr(app, "DisplayAlerts", 0)
        try:
            app.DisplayAlerts = 0
            doc = _pick_named_item(app.Documents, document_name, app.ActiveDocument)
            if doc is None:
                raise ValueError("No active document is open in Word.")
            if act == "append_text":
                payload = str(text or "")
                if not payload:
                    raise ValueError("append_text requires non-empty text.")
                end_pos = int(doc.Content.End) - 1
                rng = doc.Range(max(0, end_pos), max(0, end_pos))
                rng.InsertAfter(("\n" if end_pos > 0 else "") + payload)
                if save:
                    doc.Save()
                readback = str(doc.Content.Text or "")[:MAX_READ_CHARS]
                verified = payload in readback or len(readback) >= MAX_READ_CHARS
            elif act == "replace_text":
                needle = str(find_text or "")
                if not needle:
                    raise ValueError("replace_text requires non-empty find_text.")
                find_obj = doc.Content.Find
                replaced = bool(find_obj.Execute(needle, False, False, False, False, False, True, 1, False, str(replace_text or ""), 2))
                if save and replaced:
                    doc.Save()
                readback = str(doc.Content.Text or "")[:MAX_READ_CHARS]
                verified = replaced
            else:
                readback = str(doc.Content.Text or "")[:MAX_READ_CHARS]
                verified = True
            return {
                "verified": verified,
                "mode": "com_open_word",
                "action": act,
                "document": str(getattr(doc, "Name", "") or ""),
                "saved": bool(save and act != "read_text"),
                "text": readback,
            }
        finally:
            try:
                app.DisplayAlerts = prev_alerts
            except Exception:
                pass

    return _run_with_timeout(_op, timeout_s=timeout_s, loader=loader)


def powerpoint_edit_open_presentation(
    *,
    action: str = "add_slide",
    title: str = "",
    bullets: Sequence[str] = (),
    slide_index: int = 0,
    presentation_name: str = "",
    save: bool = False,
    timeout_s: float = DEFAULT_TIMEOUT_S,
    loader: Callable[[], tuple[Any, Any, Any]] = _load_com,
) -> dict[str, Any]:
    """Read or edit an already-open PowerPoint presentation via COM without quitting PowerPoint."""
    act = str(action or "").strip().lower()
    if act not in ("add_slide", "update_slide", "read_slides"):
        raise ValueError(f"Unsupported PowerPoint COM action: {action!r}")
    bullet_list = [str(b) for b in (bullets or ())]
    if args_contain_secret({"title": title, "bullets": bullet_list}):
        raise ValueError("Refused writing secret-like content into PowerPoint.")

    def _read_slide_texts(pres: Any) -> list[list[str]]:
        out_slides: list[list[str]] = []
        count = int(getattr(pres.Slides, "Count", 0) or 0)
        for i in range(1, min(count, 100) + 1):
            slide = pres.Slides(i)
            texts: list[str] = []
            shapes_count = int(getattr(slide.Shapes, "Count", 0) or 0)
            for j in range(1, shapes_count + 1):
                shape = slide.Shapes(j)
                if getattr(shape, "HasTextFrame", False):
                    tf = shape.TextFrame
                    if getattr(tf, "HasText", False):
                        texts.append(str(tf.TextRange.Text or ""))
            out_slides.append(texts)
        return out_slides

    def _apply_text(slide: Any, new_title: str, new_bullets: Sequence[str]) -> None:
        if new_title and getattr(slide.Shapes, "Title", None) is not None:
            slide.Shapes.Title.TextFrame.TextRange.Text = str(new_title)
        if new_bullets:
            placeholders = getattr(slide.Shapes, "Placeholders", None)
            if placeholders is not None and int(getattr(placeholders, "Count", 0) or 0) >= 2:
                placeholders(2).TextFrame.TextRange.Text = "\n".join(str(b) for b in new_bullets)

    def _op(_pythoncom: Any, win32client: Any, _win32process: Any, _owned_pids: list[int]) -> dict[str, Any]:
        app = win32client.GetActiveObject("PowerPoint.Application")
        pres = _pick_named_item(app.Presentations, presentation_name, app.ActivePresentation)
        if pres is None:
            raise ValueError("No active presentation is open in PowerPoint.")
        if act == "add_slide":
            next_idx = int(getattr(pres.Slides, "Count", 0) or 0) + 1
            slide = pres.Slides.Add(next_idx, 2)  # ppLayoutText
            _apply_text(slide, title, bullet_list)
            if save:
                pres.Save()
        elif act == "update_slide":
            idx = int(slide_index or 1)
            count = int(getattr(pres.Slides, "Count", 0) or 0)
            if not (1 <= idx <= count):
                raise ValueError(f"slide_index {idx} out of range 1..{count}.")
            _apply_text(pres.Slides(idx), title, bullet_list)
            if save:
                pres.Save()
        slides_data = _read_slide_texts(pres)
        return {
            "verified": True,
            "mode": "com_open_powerpoint",
            "action": act,
            "presentation": str(getattr(pres, "Name", "") or ""),
            "saved": bool(save and act != "read_slides"),
            "slide_count": len(slides_data),
            "slides": slides_data,
        }

    return _run_with_timeout(_op, timeout_s=timeout_s, loader=loader)


def edit_open_office(
    app: str,
    action: str,
    args: Mapping[str, Any],
    *,
    timeout_s: float = DEFAULT_TIMEOUT_S,
    loader: Callable[[], tuple[Any, Any, Any]] = _load_com,
) -> dict[str, Any]:
    """Unified dispatcher for already-open Excel, Word, or PowerPoint COM actions."""
    target = str(app or "").strip().lower()
    if target in ("excel", "xlsx", "spreadsheet"):
        return excel_edit_open_workbook(
            action=action,
            rows=args.get("rows"),
            sheet_name=str(args.get("sheet_name") or ""),
            start_cell=str(args.get("start_cell") or "A1"),
            cell_range=str(args.get("cell_range") or ""),
            workbook_name=str(args.get("document_name") or args.get("workbook_name") or ""),
            allow_formulas=bool(args.get("allow_formulas", False)),
            recalc=bool(args.get("recalc", True)),
            save=bool(args.get("save", False)),
            timeout_s=timeout_s,
            loader=loader,
        )
    if target in ("word", "docx", "document"):
        return word_edit_open_document(
            action=action,
            text=str(args.get("text") or ""),
            find_text=str(args.get("find_text") or ""),
            replace_text=str(args.get("replace_text") or ""),
            document_name=str(args.get("document_name") or ""),
            save=bool(args.get("save", False)),
            timeout_s=timeout_s,
            loader=loader,
        )
    if target in ("powerpoint", "pptx", "ppt", "slides"):
        return powerpoint_edit_open_presentation(
            action=action,
            title=str(args.get("title") or ""),
            bullets=args.get("bullets") or (),
            slide_index=int(args.get("slide_index") or 0),
            presentation_name=str(args.get("document_name") or args.get("presentation_name") or ""),
            save=bool(args.get("save", False)),
            timeout_s=timeout_s,
            loader=loader,
        )
    raise ValueError(f"Unsupported Office app: {app!r}. Choose excel, word, or powerpoint.")

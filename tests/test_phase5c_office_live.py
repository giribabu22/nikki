"""Phase 5C tests: universal live Excel TSV paste/readback, binary undo, guarded COM helper, policy & LLM guidance."""
from __future__ import annotations

import threading
import time
from pathlib import Path
from typing import Any

import pytest

from nikki.agent import files, policy, task_runner, tool_registry
from nikki.agent.adapters import LOCAL_SCHEMAS, WindowsAdapter
from nikki.agent.schemas import ActionClass, AgentAction
from nikki.agent.skills import office_com, office_skills


class _FakeSpreadsheetDriver:
    def __init__(self, readback_sequence: list[str]) -> None:
        self.clip = ""
        self.events: list[tuple[str, Any]] = []
        self._readbacks = list(readback_sequence)

    def clipboard_write(self, text: str) -> dict[str, Any]:
        self.clip = text
        self.events.append(("clipboard_write", text))
        return {"ok": True}

    def clipboard_read(self) -> dict[str, Any]:
        val = self._readbacks.pop(0) if self._readbacks else self.clip
        self.events.append(("clipboard_read", val))
        return {"text": val}

    def hotkey(self, window: str, keys: str, **kw: Any) -> dict[str, Any]:
        self.events.append(("hotkey", (window, keys, kw)))
        return {"ok": True}

    def type_text(self, window: str, text: str, **kw: Any) -> dict[str, Any]:
        self.events.append(("type_text", (window, text, kw)))
        return {"ok": True}


def test_cell_range_helpers_and_formula_safe_roundtrip():
    assert office_skills.parse_cell_ref("A1") == (0, 0)
    assert office_skills.parse_cell_ref("$C$12") == (11, 2)
    assert office_skills.normalize_range_ref("B2", [["X", "Y"], [1, 2], [3, 4]]) == ("B2", "C4")
    with pytest.raises(ValueError):
        office_skills.parse_cell_ref("bad-ref")

    # Formula cells return evaluated values without failing non-formula equality.
    check = office_skills.verify_excel_roundtrip(
        [["Item", "Total"], ["Sum", "=SUM(B2:B2)"]],
        "Item\tTotal\r\nSum\t42\r\n",
        allow_formulas=True,
        numeric_tolerance=True,
    )
    assert check["verified"] is True
    assert check["formula_values"] == {"B2": "42"}

    # Non-formula neutralized strings tolerate quote-kept or quote-stripped readback.
    safe_check = office_skills.verify_excel_roundtrip(
        [["=1+1"]],
        "'=1+1\n",
        allow_formulas=False,
    )
    assert safe_check["verified"] is True

    # Numeric formatting tolerance handles 10 vs 10.0.
    num_check = office_skills.verify_excel_roundtrip([[10]], "10.0\n", numeric_tolerance=True)
    assert num_check["verified"] is True


def test_paste_table_live_happy_retry_mismatch_and_guards():
    # Happy path with target_cell navigation.
    drv = _FakeSpreadsheetDriver(["Name\tScore\r\nAlice\t10\r\n"])
    res = office_skills.paste_table_live(
        drv,
        "Book1 - Excel",
        [["Name", "Score"], ["Alice", 10]],
        target_cell="B2",
        settle_s=0.0,
        expected_hwnd=77,
    )
    assert res["verified"] is True
    assert res["range"] == "B2:C3"
    assert ("type_text", ("Book1 - Excel", "B2", {"expected_hwnd": 77})) in drv.events

    # Collapsed selection retry (LibreOffice Calc / WPS style): first Ctrl+C returns 1 cell.
    drv_retry = _FakeSpreadsheetDriver(["A", "A\tB\n1\t2\n"])
    res_retry = office_skills.paste_table_live(
        drv_retry,
        "Untitled 1 - LibreOffice Calc",
        [["A", "B"], [1, 2]],
        target_cell="A1",
        settle_s=0.0,
    )
    assert res_retry["verified"] is True
    assert ("type_text", ("Untitled 1 - LibreOffice Calc", "A1:B2", {})) in drv_retry.events

    # Mismatch fails verification honestly.
    drv_bad = _FakeSpreadsheetDriver(["A\tB\n1\t99\n"])
    res_bad = office_skills.paste_table_live(drv_bad, "Book1 - Excel", [["A", "B"], [1, 2]], settle_s=0.0)
    assert res_bad["verified"] is False
    assert res_bad["mismatches"] == [{"cell": "B2", "expected": "2", "actual": "99"}]

    # Secret and unsafe formula blocked before touching clipboard.
    drv_guard = _FakeSpreadsheetDriver([])
    with pytest.raises(ValueError, match="secret"):
        office_skills.paste_table_live(drv_guard, "Excel", [["sk-1234567890abcdef"]], settle_s=0.0)
    with pytest.raises(ValueError, match="formula"):
        office_skills.paste_table_live(drv_guard, "Excel", [["=HYPERLINK(\"http://x\")"]], allow_formulas=True, settle_s=0.0)
    assert drv_guard.events == []


def test_office_disk_builds_support_files_undo(tmp_path: Path, monkeypatch):
    docs = tmp_path / "Documents"
    docs.mkdir()
    monkeypatch.setattr(files, "home", lambda: tmp_path)
    monkeypatch.setattr(files, "_undo_log_path", lambda: tmp_path / "data" / "file_undo.json")
    adapter = WindowsAdapter.__new__(WindowsAdapter)

    xlsx_path = docs / "budget.xlsx"
    res1 = adapter.run_office_skill("excel_build_xlsx", {"path": str(xlsx_path), "rows": [["A"], [1]]})
    assert res1.ok and res1.data.get("undo_id")
    first_bytes = xlsx_path.read_bytes()

    # Overwrite with undo preserves original bytes.
    res2 = adapter.run_office_skill(
        "excel_build_xlsx", {"path": str(xlsx_path), "rows": [["B"], [2]], "overwrite": True}
    )
    assert res2.ok and xlsx_path.read_bytes() != first_bytes
    ok, _msg = files.undo_last()
    assert ok and xlsx_path.read_bytes() == first_bytes

    # Undo creation removes the created file.
    ok2, _msg2 = files.undo_last()
    assert ok2 and not xlsx_path.exists()


class _FakePythonCOM:
    def __init__(self) -> None:
        self.init_calls = 0
        self.uninit_calls = 0

    def CoInitialize(self) -> None:
        self.init_calls += 1

    def CoUninitialize(self) -> None:
        self.uninit_calls += 1


class _FakeCollection:
    def __init__(self, items: list[Any]) -> None:
        self._items = items

    @property
    def Count(self) -> int:
        return len(self._items)

    def Item(self, idx: int) -> Any:
        return self._items[idx - 1]

    def __call__(self, idx: int) -> Any:
        return self._items[idx - 1]


class _FakeRange:
    def __init__(self, value: Any = None) -> None:
        self.Value = value
        self.Text = "" if value is None else str(value)
        self.End = len(self.Text) + 1
        self.Find = self

    def InsertAfter(self, text: str) -> None:
        self.Text += text
        self.End = len(self.Text) + 1

    def Execute(self, needle, *_a) -> bool:
        repl = _a[8] if len(_a) > 8 else ""
        if needle not in self.Text:
            return False
        self.Text = self.Text.replace(needle, str(repl))
        return True


class _FakeSheet:
    def __init__(self, name: str = "Sheet1") -> None:
        self.Name = name
        self.ranges: dict[str, _FakeRange] = {}
        self.UsedRange = _FakeRange((("Item", "Total"), ("Sum", 15)))
        self.calculated = False

    def Range(self, addr: str) -> _FakeRange:
        return self.ranges.setdefault(addr, _FakeRange((("A", "B"), (1, 2))))

    def Calculate(self) -> None:
        self.calculated = True


class _FakeWorkbook:
    def __init__(self, name: str = "Book1.xlsx") -> None:
        self.Name = name
        self.ActiveSheet = _FakeSheet()
        self.Worksheets = _FakeCollection([self.ActiveSheet])
        self.saved = False
        self.closed = False

    def Save(self) -> None:
        self.saved = True

    def Close(self, SaveChanges: bool = False) -> None:
        self.closed = True


class _FakeExcelApp:
    def __init__(self, wb: _FakeWorkbook, *, fail_calc: bool = False) -> None:
        self.Hwnd = 42
        self.Visible = True
        self.DisplayAlerts = True
        self.AskToUpdateLinks = True
        self.AutomationSecurity = 1
        self.ActiveWorkbook = wb
        self.Workbooks = _FakeCollection([wb])
        self.Workbooks.Open = lambda *_a, **_kw: wb  # type: ignore[attr-defined]
        self.quit_called = False
        self.calc_called = False
        self._fail_calc = fail_calc

    def CalculateFull(self) -> None:
        self.calc_called = True
        if self._fail_calc:
            raise RuntimeError("calc boom")

    def Quit(self) -> None:
        self.quit_called = True


class _FakeWordApp:
    def __init__(self) -> None:
        self.DisplayAlerts = 1
        self.quit_called = False
        rng = _FakeRange("Hello world")

        class _Doc:
            Name = "Report.docx"
            Content = rng

            def Range(self, _s: int, _e: int) -> _FakeRange:
                return rng

            def Save(self) -> None:
                self.saved = True

        self.ActiveDocument = _Doc()
        self.Documents = _FakeCollection([self.ActiveDocument])

    def Quit(self) -> None:
        self.quit_called = True


class _FakePowerPointApp:
    def __init__(self) -> None:
        self.quit_called = False
        slides_list: list[Any] = []

        class _TextFrame:
            def __init__(self, text: str = "") -> None:
                self.HasText = True
                self.TextRange = type("TR", (), {"Text": text})()

        class _Shape:
            def __init__(self, text: str = "") -> None:
                self.HasTextFrame = True
                self.TextFrame = _TextFrame(text)

        class _Shapes:
            def __init__(self) -> None:
                self.Title = _Shape("")
                self._ph = [_Shape(""), _Shape("")]
                self.Placeholders = _FakeCollection(self._ph)

            @property
            def Count(self) -> int:
                return 2

            def __call__(self, idx: int) -> _Shape:
                return self.Title if idx == 1 else self._ph[1]

        class _Slide:
            def __init__(self) -> None:
                self.Shapes = _Shapes()

        class _Slides(_FakeCollection):
            def Add(self, _idx: int, _layout: int) -> _Slide:
                s = _Slide()
                slides_list.append(s)
                return s

        class _Pres:
            Name = "Deck.pptx"
            Slides = _Slides(slides_list)
            saved = False

            def Save(self) -> None:
                self.saved = True

        self.ActivePresentation = _Pres()
        self.Presentations = _FakeCollection([self.ActivePresentation])

    def Quit(self) -> None:
        self.quit_called = True


def test_com_recalc_cleanup_and_open_office_edits(tmp_path: Path, monkeypatch):
    docs = tmp_path / "Documents"
    docs.mkdir()
    wb_path = docs / "model.xlsx"
    wb_path.write_bytes(b"placeholder")
    monkeypatch.setattr(files, "home", lambda: tmp_path)

    # 1. Headless recalc disables alerts & macros, calculates, saves, closes, and quits.
    pcom = _FakePythonCOM()
    wb = _FakeWorkbook()
    excel = _FakeExcelApp(wb)
    client = type("C", (), {"DispatchEx": staticmethod(lambda _p: excel), "GetActiveObject": staticmethod(lambda _p: excel)})
    res = office_com.excel_recalc_workbook(str(wb_path), save=True, loader=lambda: (pcom, client, None))
    assert res["verified"] is True and res["saved"] is True
    assert excel.Visible is False and excel.DisplayAlerts is False
    assert excel.AutomationSecurity == 3
    assert excel.calc_called and wb.saved and wb.closed and excel.quit_called
    assert pcom.init_calls == 1 and pcom.uninit_calls == 1

    # 2. Headless recalc STILL closes workbook and quits Excel on exception.
    wb_err = _FakeWorkbook()
    excel_err = _FakeExcelApp(wb_err, fail_calc=True)
    client_err = type("C", (), {"DispatchEx": staticmethod(lambda _p: excel_err)})
    with pytest.raises(RuntimeError, match="calc boom"):
        office_com.excel_recalc_workbook(str(wb_path), loader=lambda: (pcom, client_err, None))
    assert wb_err.closed and excel_err.quit_called

    # 3. Attached open Excel edit NEVER calls Quit().
    wb_open = _FakeWorkbook()
    excel_open = _FakeExcelApp(wb_open)
    client_open = type("C", (), {"GetActiveObject": staticmethod(lambda _p: excel_open)})
    ex_res = office_com.edit_open_office(
        "excel",
        "write_cells",
        {"rows": [["Name", "Qty"], ["Pen", 3]], "start_cell": "B2", "recalc": True},
        loader=lambda: (pcom, client_open, None),
    )
    assert ex_res["verified"] is True and ex_res["range"] == "B2:C3"
    assert wb_open.ActiveSheet.calculated is True
    assert excel_open.quit_called is False

    # 4. Attached Word append/replace/read NEVER calls Quit().
    word = _FakeWordApp()
    client_w = type("C", (), {"GetActiveObject": staticmethod(lambda _p: word)})
    w_res = office_com.edit_open_office(
        "word", "append_text", {"text": "New line"}, loader=lambda: (pcom, client_w, None)
    )
    assert w_res["verified"] is True and "New line" in w_res["text"] and word.quit_called is False
    w_rep = office_com.edit_open_office(
        "word", "replace_text", {"find_text": "world", "replace_text": "team"}, loader=lambda: (pcom, client_w, None)
    )
    assert w_rep["verified"] is True and "Hello team" in w_rep["text"]

    # 5. Attached PowerPoint add/update/read NEVER calls Quit().
    ppt = _FakePowerPointApp()
    client_p = type("C", (), {"GetActiveObject": staticmethod(lambda _p: ppt)})
    p_res = office_com.edit_open_office(
        "powerpoint",
        "add_slide",
        {"title": "Summary", "bullets": ["Item 1", "Item 2"]},
        loader=lambda: (pcom, client_p, None),
    )
    assert p_res["verified"] is True and p_res["slide_count"] == 1 and ppt.quit_called is False

    # 6. Secret payloads rejected.
    with pytest.raises(ValueError, match="secret"):
        office_com.edit_open_office("word", "append_text", {"text": "password=hunter2"}, loader=lambda: (pcom, client_w, None))


def test_com_timeout_aborts_cleanly():
    pcom = _FakePythonCOM()
    gate = threading.Event()

    class _SlowClient:
        @staticmethod
        def DispatchEx(_p: str) -> Any:
            gate.wait(timeout=5.0)
            return None

    t0 = time.monotonic()
    with pytest.raises(office_com.COMTimeoutError):
        office_com._run_with_timeout(
            lambda _pc, cl, _wp, _pids: (cl.DispatchEx("Excel.Application"), {})[1],
            timeout_s=0.5,
            loader=lambda: (pcom, _SlowClient, None),
        )
    gate.set()
    assert time.monotonic() - t0 < 2.0


def test_phase5c_policy_registry_and_local_llm_prompts():
    # Registry and LOCAL_SCHEMAS match.
    for name in ("excel_paste_live", "office_recalc", "office_edit_open"):
        assert name in LOCAL_SCHEMAS
        assert tool_registry.get(name) is not None

    # Policy classification checks.
    assert policy.classify(AgentAction(adapter="windows", tool="excel_paste_live", args={"window": "Excel", "rows": [["a"]]})).needs_approval is True
    assert policy.classify(AgentAction(adapter="windows", tool="excel_paste_live", args={"window": "Excel", "rows": [["sk-1234567890abcdef"]]})).allowed is False

    assert policy.classify(AgentAction(adapter="files", tool="office_recalc", args={"path": "a.xlsx", "save": False})).action_class == ActionClass.READ
    assert policy.classify(AgentAction(adapter="windows", tool="office_edit_open", args={"app": "excel", "action": "read_cells"})).action_class == ActionClass.READ
    assert policy.classify(AgentAction(adapter="windows", tool="office_edit_open", args={"app": "word", "action": "append_text", "text": "hi"})).needs_approval is True
    assert policy.classify(AgentAction(adapter="windows", tool="office_edit_open", args={"app": "word", "action": "append_text", "text": "api_key=sk-1234567890abcdef"})).allowed is False

    # Prompts teach local LLMs which tool fits each case.
    assert "excel_paste_live" in task_runner.APPS_SYSTEM_PROMPT
    assert "office_recalc" in task_runner.APPS_SYSTEM_PROMPT
    assert "office_edit_open" in task_runner.APPS_SYSTEM_PROMPT
    assert "office_recalc" in task_runner.FILES_SYSTEM_PROMPT
    assert "excel_paste_live" in task_runner.HYBRID_SYSTEM_PROMPT

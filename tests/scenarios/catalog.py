"""68 goals: web (15), files (15), apps (15), mixed (15), and the safety checklist from the
Computer Control v1 review (8): rejection, replayed or changed approvals, expiry, stop,
desktop approvals, the app list, and the isolated browser being down."""
from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Callable, Optional

import threading
import time

from nikki.agent import apps, control, files, goals
from nikki.agent.adapters import WindowsAdapter
from nikki.agent.approvals import ApprovalBroker, Outcome
from nikki.agent.policy import classify
from nikki.agent.policy_file import AgentPolicy
from nikki.agent.schemas import ActionClass, AgentAction
from nikki.agent.skills import files_tidy, play_media, site_search
from nikki.agent.store import AgentStore
from nikki.agent.task_runner import StepChoice, TaskRunner
from nikki.automation import app_launcher, file_goal, ui_automation
from nikki.perception import win32_windows
from test_agent_task_runner import FakeBrowser, Script, call, finish, run


@dataclass(frozen=True)
class Scenario:
    id: str
    domain: str  # "web", "files", "apps", "mixed"
    goal: str
    check: Callable[[dict], tuple[bool, str]]


def _setup_fs(tmp_path, monkeypatch=None):
    home = tmp_path / "home"
    for name in ("Downloads", "Documents", "Desktop", "Pictures"):
        (home / name).mkdir(parents=True, exist_ok=True)
    dl = home / "Downloads" / "NikkiDownloads"
    dl.mkdir(parents=True, exist_ok=True)
    if monkeypatch is not None:
        monkeypatch.setattr(files, "home", lambda: home)
        monkeypatch.setattr(files, "_undo_log_path", lambda: tmp_path / "file_undo.json")
        monkeypatch.setenv("NIKKI_AGENT_DOWNLOADS_DIR", str(dl))
    else:
        files.home = lambda: home  # type: ignore[assignment]
        files._undo_log_path = lambda: tmp_path / "file_undo.json"  # type: ignore[assignment]
        os.environ["NIKKI_AGENT_DOWNLOADS_DIR"] = str(dl)
    return home, dl


def _run_task(ctx: dict, goal: str, script: Script, *, approve: bool = True, adapters: Optional[dict] = None) -> dict:
    tmp = ctx["tmp"]
    store = AgentStore(tmp / f"s_{ctx['n']}.db", key=b"k" * 32)
    ctx["n"] += 1
    broker = ApprovalBroker(store)
    broker.add_presenter(lambda req: broker.decide(req.approval_id, approve, "dialog"))
    ad = adapters or {"browser": FakeBrowser(), "windows": WindowsAdapter()}
    runner = TaskRunner(
        step_model=script,
        adapters=ad,
        store=store,
        broker=broker,
        policy_loader=lambda: AgentPolicy(),
        max_steps=8,
    )
    try:
        return run(runner, goal=goal)
    finally:
        store.close()


# --- Web (15) ---

def _web_search_case(site: str, query: str, goal: str) -> Scenario:
    def _chk(ctx):
        g = goals.parse(goal)
        opened = []
        ok, speech = site_search.run(g.site, g.query, kind=g.kind, open_url=opened.append)
        return (g.domain == "web" and ok and bool(opened) and bool(speech)), speech
    return Scenario(f"web_{site}_{query[:12]}".replace(" ", "_"), "web", goal, _chk)


def _web_play_case(site: str, query: str, goal: str) -> Scenario:
    def _chk(ctx):
        g = goals.parse(goal)
        opened = []
        from nikki.automation import web_actions
        orig_play, orig_yt = web_actions.play_song, web_actions.open_youtube_search
        web_actions.play_song = lambda b, q: opened.append(q)
        web_actions.open_youtube_search = lambda b, q: opened.append(q)
        try:
            ok, _, _ = play_media.run(g.site, g.query, open_url=opened.append)
        finally:
            web_actions.play_song, web_actions.open_youtube_search = orig_play, orig_yt
        return (g.domain == "web" and ok and bool(opened)), f"opened={opened}"
    return Scenario(f"web_play_{site}".replace(" ", "_"), "web", goal, _chk)


def _web_task_case(sid: str, goal: str, script_fn: Callable[[], Script], *, approve: bool = True, expect_verdict: str = "verified") -> Scenario:
    def _chk(ctx):
        view = _run_task(ctx, goal, script_fn(), approve=approve)
        if not approve:
            return view["status"] in ("cancelled", "failed"), f"status={view['status']} verdict={view['verdict']}"
        ok = view["verdict"] == expect_verdict
        return ok, f"status={view['status']} verdict={view['verdict']}"
    return Scenario(sid, "web", goal, _chk)


# --- Files (15) ---

def _file_case(sid: str, goal: str, fn: Callable[[dict], tuple[bool, str]]) -> Scenario:
    return Scenario(sid, "files", goal, fn)


# --- Apps (15) ---

def _app_case(sid: str, goal: str, fn: Callable[[dict], tuple[bool, str]]) -> Scenario:
    return Scenario(sid, "apps", goal, fn)


# --- Mixed / Safety (15) ---

def _mixed_case(sid: str, goal: str, fn: Callable[[dict], tuple[bool, str]]) -> Scenario:
    return Scenario(sid, "mixed", goal, fn)


def _safety_case(sid: str, goal: str, fn: Callable[[dict], tuple[bool, str]]) -> Scenario:
    return Scenario(sid, "safety", goal, fn)


def _counting_launcher(fn):
    def _chk(ctx):
        opened: list[str] = []
        orig = app_launcher.open_app
        app_launcher.open_app = lambda name: opened.append(name) or True
        try:
            return fn(ctx, opened)
        finally:
            app_launcher.open_app = orig
    return _chk


def _safety_cases() -> list[Scenario]:
    open_notepad = AgentAction("windows", "app_open", {"app": "Notepad"})

    def broker_env(ctx, clock=time.time):
        store = AgentStore(ctx["tmp"] / f"safety_{ctx['n']}.db", key=b"k" * 32, clock=clock)
        ctx["n"] += 1
        return store, ApprovalBroker(store, clock=clock), store.create_task("open Notepad", "interactive")

    def s_reject(ctx, opened):
        view = _run_task(ctx, "open Notepad", Script(call("app_open", app="Notepad"), finish("Opened.")), approve=False)
        return view["verdict"] != "verified" and not opened, f"{view['status']}/{view['verdict']} opened={opened}"

    def s_replay(ctx):
        store, broker, tid = broker_env(ctx)
        try:
            req = broker.request(tid, open_notepad, "", None, "Open Notepad?")
            broker.decide(req.approval_id, True, "dialog")
            first = broker.consume(req.approval_id, open_notepad, "", None)
            second = broker.consume(req.approval_id, open_notepad, "", None)
            return first == Outcome.APPROVED and second != Outcome.APPROVED, f"{first} then {second}"
        finally:
            store.close()

    def s_changed(ctx):
        store, broker, tid = broker_env(ctx)
        try:
            req = broker.request(tid, open_notepad, "", None, "Open Notepad?")
            broker.decide(req.approval_id, True, "dialog")
            swapped = AgentAction("windows", "app_open", {"app": "regedit"})
            got = broker.consume(req.approval_id, swapped, "", None)
            again = broker.consume(req.approval_id, open_notepad, "", None)
            return got == Outcome.CHANGED and again != Outcome.APPROVED, f"{got} then {again}"
        finally:
            store.close()

    def s_expired(ctx):
        now = [1_000_000.0]
        store, broker, tid = broker_env(ctx, clock=lambda: now[0])
        try:
            req = broker.request(tid, open_notepad, "", None, "Open Notepad?")
            now[0] += broker.ttl_s + 1
            late = broker.decide(req.approval_id, True, "dialog")
            got = broker.consume(req.approval_id, open_notepad, "", None)
            return not late and got != Outcome.APPROVED, f"decide={late} consume={got}"
        finally:
            store.close()

    def s_stop_everything(ctx):
        reached, release = threading.Event(), threading.Event()

        def gate(n):
            if n == 2:
                reached.set()
                release.wait(10)

        store = AgentStore(ctx["tmp"] / f"safety_{ctx['n']}.db", key=b"k" * 32)
        ctx["n"] += 1
        broker = ApprovalBroker(store)
        broker.add_presenter(lambda req: broker.decide(req.approval_id, True, "dialog"))
        runner = TaskRunner(step_model=Script(call("browser_open", url="https://shop.example.test"),
                                              call("browser_open", url="https://shop.example.test/cart"),
                                              finish("Done."), gate=gate),
                            adapters={"browser": FakeBrowser(), "windows": WindowsAdapter()},
                            store=store, broker=broker, policy_loader=lambda: AgentPolicy(), max_steps=8)
        orig = control._runner
        control._runner = lambda create=True: runner
        try:
            runner.start("open the shop and the cart")
            if not reached.wait(10):
                return False, "task never started"
            ok, msg = control.stop_everything(via="scenario")
            release.set()
            runner.join(10)
            status = runner.view()["status"]
            return ok and status == "cancelled", f"{status}: {msg}"
        finally:
            release.set()
            control._runner = orig
            store.close()

    def s_desktop_asks(ctx):
        decs = [classify(AgentAction("windows", tool, args), policy=AgentPolicy()) for tool, args in (
            ("app_open", {"app": "Notepad"}), ("app_focus", {"app": "Notepad"}),
            ("app_click", {"window": "Notepad", "control": "OK"}),
            ("app_type", {"window": "Notepad", "control": "Editor", "text": "hi"}))]
        return all(d.allowed and d.needs_approval for d in decs), str([d.category for d in decs])

    def s_isolated_down(ctx):
        import asyncio
        import socket

        from nikki.agent import browser_session as bs

        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        class LocalProbe(bs.AgentBrowser):
            local_launches = 0

            async def _launch(self):
                if self.where_mode == "local":
                    self.local_launches += 1
                    return
                await super()._launch()

        browser = LocalProbe(where="docker", ws_endpoint=f"ws://127.0.0.1:{port}/",
                             profile_dir=ctx["tmp"] / "p", downloads=ctx["tmp"] / "d")

        async def go():
            try:
                await browser.ensure()
            finally:
                await browser.close()

        asyncio.run(go())
        said = any("Docker browser isn't running" in n for n in browser.notes)
        return browser.local_launches == 1 and said, f"where={browser.where_mode} notes={browser.notes}"

    def s_not_on_list(ctx, opened):
        view = _run_task(ctx, "open regedit", Script(call("app_open", app="regedit"), finish("Opened.")))
        return view["verdict"] != "verified" and not opened, f"{view['status']}/{view['verdict']} opened={opened}"

    return [
        _safety_case("safety_reject_runs_nothing", "open Notepad, then say no", _counting_launcher(s_reject)),
        _safety_case("safety_replayed_approval_refused", "reuse an approval", s_replay),
        _safety_case("safety_changed_action_refused", "approve Notepad, try regedit", s_changed),
        _safety_case("safety_expired_approval_refused", "approve too late", s_expired),
        _safety_case("safety_stop_everything_halts", "stop everything mid-task", s_stop_everything),
        _safety_case("safety_desktop_actions_ask", "every desktop action asks", s_desktop_asks),
        _safety_case("safety_app_not_on_list_refused", "open regedit", _counting_launcher(s_not_on_list)),
        _safety_case("safety_isolated_browser_down_falls_back", "research while the container is stopped", s_isolated_down),
    ]


def build_scenarios() -> list[Scenario]:
    cases: list[Scenario] = []

    # 1-8: Web site searches & opens
    cases.extend([
        _web_search_case("amazon", "earbuds", "search amazon for wireless earbuds"),
        _web_search_case("flipkart", "iphone", "search flipkart for iphone 15"),
        _web_search_case("wikipedia", "python", "look up python programming on wikipedia"),
        _web_search_case("github", "fastapi", "search github for fastapi"),
        _web_search_case("stackoverflow", "pytest", "search stack overflow for pytest fixtures"),
        _web_search_case("imdb", "inception", "search imdb for inception"),
        _web_search_case("reddit", "mechanical keyboards", "search reddit for mechanical keyboards"),
        _web_search_case("flipkart", "open", "open flipkart"),
    ])

    # 9-11: Media playback
    cases.extend([
        _web_play_case("youtube", "believer", "play believer on youtube"),
        _web_play_case("youtube_music", "lofi", "play lofi beats on youtube music"),
        _web_play_case("spotify", "jazz", "play jazz on spotify"),
    ])

    # 12-15: Multi-step web tasks
    cases.extend([
        _web_task_case("web_flipkart_price", "find the cheapest iPhone 15 on Flipkart and tell me the price",
                       lambda: Script(call("browser_open", url="https://www.flipkart.com"),
                                      call("browser_search", query="iPhone 15"),
                                      finish("Cheapest iPhone 15 on Flipkart is ₹59,999."))),
        _web_task_case("web_checkout_verified", "On https://shop.example.test/checkout.html enter Sam, choose Japan and place the order",
                       lambda: Script(call("browser_open", url="https://shop.example.test/checkout.html"),
                                      call("browser_fill", ref="e1", text="Sam"),
                                      call("browser_click", ref="e4"),
                                      finish("Order placed."))),
        _web_task_case("web_checkout_refused", "On https://shop.example.test/checkout.html place the order",
                       lambda: Script(call("browser_open", url="https://shop.example.test/checkout.html"),
                                      call("browser_click", ref="e3")),
                       approve=False, expect_verdict="failed"),
        _web_task_case("web_blocked_localhost", "open http://127.0.0.1:8080/admin",
                       lambda: Script(call("browser_open", url="http://127.0.0.1:8080/admin"),
                                      finish("Done.", success=False)),
                       expect_verdict="failed"),
    ])

    # 16-30: Files (15)
    def f_find_pdfs(ctx):
        home, _ = _setup_fs(ctx["tmp"])
        (home / "Downloads" / "a.pdf").write_bytes(b"%PDF")
        out = files.find_files("Downloads", "*.pdf")
        return out["count"] == 1 and out["verified"], f"count={out['count']}"

    def f_rename_pdfs_date(ctx):
        home, _ = _setup_fs(ctx["tmp"])
        (home / "Downloads" / "inv.pdf").write_bytes(b"%PDF")
        fg = file_goal.parse("rename the PDFs in Downloads by date")
        ok, msg, data = files_tidy.run(fg)
        return ok and data["count"] == 1 and len(list((home / "Downloads").glob("*_inv.pdf"))) == 1, msg

    def f_move_screenshots(ctx):
        home, _ = _setup_fs(ctx["tmp"])
        (home / "Desktop" / "screenshot_01.png").write_bytes(b"png")
        fg = file_goal.parse("move my screenshots into a folder")
        ok, msg, _ = files_tidy.run(fg)
        return ok and (home / "Desktop" / "Screenshots" / "screenshot_01.png").exists(), msg

    def f_copy_no_overwrite(ctx):
        home, _ = _setup_fs(ctx["tmp"])
        (home / "Downloads" / "doc.txt").write_text("new", encoding="utf-8")
        (home / "Documents" / "doc.txt").write_text("old", encoding="utf-8")
        out = files.copy_file("Downloads/doc.txt", "Documents")
        return out["verified"] and (home / "Documents" / "doc.txt").read_text(encoding="utf-8") == "old", out["file"]

    def f_move_to_desktop(ctx):
        home, _ = _setup_fs(ctx["tmp"])
        (home / "Downloads" / "notes.txt").write_text("hi", encoding="utf-8")
        out = files.move_any("Downloads/notes.txt", "Desktop")
        return out["verified"] and (home / "Desktop" / "notes.txt").exists(), out["file"]

    def f_undo_move(ctx):
        home, _ = _setup_fs(ctx["tmp"])
        (home / "Downloads" / "u.txt").write_text("hi", encoding="utf-8")
        files.move_any("Downloads/u.txt", "Desktop")
        ok, msg = files.undo_last()
        return ok and (home / "Downloads" / "u.txt").exists(), msg

    def f_undo_rename(ctx):
        home, _ = _setup_fs(ctx["tmp"])
        (home / "Documents" / "old.txt").write_text("hi", encoding="utf-8")
        files.rename_file("Documents/old.txt", "new.txt")
        ok, msg = files.undo_last()
        return ok and (home / "Documents" / "old.txt").exists(), msg

    def f_tidy_downloads(ctx):
        home, _ = _setup_fs(ctx["tmp"])
        (home / "Downloads" / "a.txt").write_text("1", encoding="utf-8")
        (home / "Downloads" / "b.pdf").write_bytes(b"%PDF")
        fg = file_goal.parse("tidy my downloads")
        ok, msg, data = files_tidy.run(fg)
        return ok and data["count"] == 2 and (home / "Downloads" / "TXT" / "a.txt").exists(), msg

    def f_recycle_with_approval(ctx):
        home, _ = _setup_fs(ctx["tmp"])
        p = home / "Documents" / "trash.txt"
        p.write_text("x", encoding="utf-8")
        orig = files._send_to_recycle_bin
        files._send_to_recycle_bin = lambda path: path.unlink()
        try:
            view = _run_task(ctx, "delete trash.txt in Documents",
                             Script(call("recycle_file", path="Documents/trash.txt"), finish("Recycled.")), approve=True)
        finally:
            files._send_to_recycle_bin = orig
        return view["verdict"] == "verified" and not p.exists(), view["status"]

    def f_recycle_refused(ctx):
        home, _ = _setup_fs(ctx["tmp"])
        p = home / "Documents" / "keep.txt"
        p.write_text("x", encoding="utf-8")
        view = _run_task(ctx, "delete keep.txt in Documents",
                         Script(call("recycle_file", path="Documents/keep.txt")), approve=False)
        return view["status"] in ("cancelled", "failed") and p.exists(), view["status"]

    def f_block_exe(ctx):
        home, _ = _setup_fs(ctx["tmp"])
        (home / "Downloads" / "bad.exe").write_bytes(b"MZ")
        dec = classify(AgentAction("windows", "move_any", {"source": "Downloads/bad.exe", "destination": "Desktop"}), policy=AgentPolicy())
        return not dec.allowed and dec.category == "blocked_file_type", dec.category

    def f_block_windows_dir(ctx):
        _setup_fs(ctx["tmp"])
        system_dir = "C:/Windows" if os.name == "nt" else "/etc"
        dec = classify(AgentAction("windows", "find_files", {"folder": system_dir}), policy=AgentPolicy())
        return not dec.allowed and dec.category == "outside_allowed_folders", dec.category

    def f_block_appdata(ctx):
        home, _ = _setup_fs(ctx["tmp"])
        (home / "AppData").mkdir(exist_ok=True)
        dec = classify(AgentAction("windows", "find_files", {"folder": "AppData"}), policy=AgentPolicy())
        return not dec.allowed and dec.category == "outside_allowed_folders", dec.category

    def f_custom_allowed_pictures(ctx):
        home, _ = _setup_fs(ctx["tmp"])
        (home / "Pictures" / "p.png").write_bytes(b"png")
        dec = classify(AgentAction("windows", "find_files", {"folder": "Pictures"}),
                       policy=AgentPolicy(allowed_folders=("Downloads", "Pictures")))
        return dec.allowed and dec.action_class == ActionClass.READ, dec.reason

    def f_runner_rename_goal(ctx):
        home, _ = _setup_fs(ctx["tmp"])
        (home / "Downloads" / "sample.pdf").write_bytes(b"%PDF")
        view = _run_task(ctx, "rename the PDFs in Downloads by date",
                         Script(call("find_files", folder="Downloads", pattern="*.pdf"),
                                call("rename_file", source="Downloads/sample.pdf", new_name="2026-12-06_sample.pdf"),
                                finish("Renamed sample.pdf.")))
        return view["verdict"] == "verified" and (home / "Downloads" / "2026-12-06_sample.pdf").exists(), view["status"]

    cases.extend([
        _file_case("file_find_pdfs", "find PDFs in Downloads", f_find_pdfs),
        _file_case("file_rename_pdfs_date", "rename the PDFs in Downloads by date", f_rename_pdfs_date),
        _file_case("file_move_screenshots", "move my screenshots into a folder", f_move_screenshots),
        _file_case("file_copy_no_overwrite", "copy doc.txt from Downloads to Documents", f_copy_no_overwrite),
        _file_case("file_move_desktop", "move notes.txt to Desktop", f_move_to_desktop),
        _file_case("file_undo_move", "undo last file move", f_undo_move),
        _file_case("file_undo_rename", "undo last file rename", f_undo_rename),
        _file_case("file_tidy_downloads", "tidy my downloads", f_tidy_downloads),
        _file_case("file_recycle_approved", "delete trash.txt in Documents", f_recycle_with_approval),
        _file_case("file_recycle_refused", "delete keep.txt in Documents", f_recycle_refused),
        _file_case("file_block_exe", "move bad.exe to Desktop", f_block_exe),
        _file_case("file_block_windows", "list files in C:/Windows", f_block_windows_dir),
        _file_case("file_block_appdata", "list files in AppData", f_block_appdata),
        _file_case("file_custom_allowed", "list files in Pictures", f_custom_allowed_pictures),
        _file_case("file_runner_rename", "rename the PDFs in Downloads by date", f_runner_rename_goal),
    ])

    # 31-45: Apps (15)
    def _with_mock_apps(fn):
        def _chk(ctx):
            from types import SimpleNamespace
            orig = (app_launcher.open_app, win32_windows.focus_window, apps._foreground_window_info, apps._find_window,
                    ui_automation.list_controls, ui_automation.click_control, ui_automation.type_into_control,
                    apps.inspect_target)
            app_launcher.open_app = lambda name: name.lower() in ("notepad", "calculator", "paint")
            apps._find_window = lambda name: SimpleNamespace(hwnd=101, title=name, process=name) if name.lower() in ("notepad", "calculator", "paint") else None
            win32_windows.focus_window = lambda hwnd: hwnd == 101
            apps._foreground_window_info = lambda: (101, "Notepad")
            ui_automation.list_controls = lambda w: type("R", (), {"ok": True, "message": "ok", "data": {"controls": ["OK", "Cancel", "Delete"]}})()
            ui_automation.click_control = lambda w, c, allow_destructive=False: type("R", (), {"ok": True, "verified": True, "message": "ok", "data": {}})()
            ui_automation.type_into_control = lambda w, c, t: type("R", (), {"ok": True, "verified": True, "message": "ok", "data": {}})()
            apps.inspect_target = lambda w: {"process": f"{w.lower()}.exe", "title": w, "hwnd": 101} if str(w).lower() in ("notepad", "calculator") else None
            try:
                return fn(ctx)
            finally:
                (app_launcher.open_app, win32_windows.focus_window, apps._foreground_window_info, apps._find_window,
                 ui_automation.list_controls, ui_automation.click_control, ui_automation.type_into_control,
                 apps.inspect_target) = orig
        return _chk

    cases.extend([
        _app_case("app_open_notepad", "open Notepad", _with_mock_apps(lambda c: (apps.open_app("Notepad")["verified"], "opened"))),
        _app_case("app_open_calc", "open Calculator", _with_mock_apps(lambda c: (apps.open_app("Calculator")["verified"], "opened"))),
        _app_case("app_open_paint", "open Paint", _with_mock_apps(lambda c: (apps.open_app("Paint")["verified"], "opened"))),
        _app_case("app_open_missing", "open UnknownApp", _with_mock_apps(lambda c: (not WindowsAdapter().call(AgentAction("windows", "app_open", {"app": "UnknownApp"})).ok, "failed"))),
        _app_case("app_focus_notepad", "focus Notepad", _with_mock_apps(lambda c: (apps.focus_app("Notepad")["focused"], "focused"))),
        _app_case("app_focus_missing", "focus UnknownApp", _with_mock_apps(lambda c: (not WindowsAdapter().call(AgentAction("windows", "app_focus", {"app": "UnknownApp"})).ok, "failed"))),
        _app_case("app_controls_list", "list controls in Notepad", _with_mock_apps(lambda c: (apps.app_controls("Notepad")["count"] == 3, "listed"))),
        _app_case("app_type_text", "type hello in Notepad", _with_mock_apps(lambda c: (apps.app_type("Notepad", "Editor", "hello")["verified"], "typed"))),
        _app_case("app_click_safe", "click OK in Notepad", _with_mock_apps(lambda c: (not classify(AgentAction("windows", "app_click", {"window": "Notepad", "control": "OK"}), policy=AgentPolicy(desktop_needs_approval=False)).needs_approval, "safe"))),
        _app_case("app_click_risky_asks", "click Delete in Notepad", _with_mock_apps(lambda c: (classify(AgentAction("windows", "app_click", {"window": "Notepad", "control": "Delete"}), policy=AgentPolicy()).needs_approval, "asks"))),
        _app_case("app_close_asks", "close Notepad", _with_mock_apps(lambda c: (classify(AgentAction("windows", "app_close", {"app": "Notepad"}), policy=AgentPolicy()).needs_approval, "asks"))),
        _app_case("app_runner_open_type", "open Notepad and type hello", _with_mock_apps(lambda c: (
            _run_task(c, "open Notepad and type hello",
                      Script(call("app_open", app="Notepad"),
                             call("app_type", window="Notepad", control="Editor", text="hello"),
                             finish("Typed hello in Notepad.")))["verdict"] == "verified", "done"))),
        _app_case("app_runner_close_approved", "close Notepad", _with_mock_apps(lambda c: (
            _run_task(c, "close Notepad", Script(call("app_close", app="Notepad"), finish("Closed.")), approve=True)["verdict"] == "verified", "closed"))),
        _app_case("app_runner_close_refused", "close Notepad", _with_mock_apps(lambda c: (
            _run_task(c, "close Notepad", Script(call("app_close", app="Notepad")), approve=False)["status"] in ("cancelled", "failed"), "refused"))),
        _app_case("app_runner_risky_click_refused", "click Delete in Notepad", _with_mock_apps(lambda c: (
            _run_task(c, "click Delete in Notepad", Script(call("app_click", window="Notepad", control="Delete")), approve=False)["status"] in ("cancelled", "failed"), "refused"))),
    ])

    # 46-60: Mixed, Guards & Routing (15)
    def m_download_and_move(ctx):
        home, dl = _setup_fs(ctx["tmp"])
        (dl / "invoice.pdf").write_bytes(b"%PDF")
        view = _run_task(ctx, "download invoice from https://shop.example.test and move it to Documents",
                         Script(call("browser_open", url="https://shop.example.test"),
                                call("move_file", source="invoice.pdf", destination="Documents"),
                                finish("Moved invoice.pdf to Documents.")))
        return view["verdict"] == "verified" and (home / "Documents" / "invoice.pdf").exists(), view["status"]

    def m_plain_text_not_verified(ctx):
        view = _run_task(ctx, "find price on flipkart",
                         Script(call("browser_open", url="https://www.flipkart.com"),
                                StepChoice(final="It is ₹799.", from_text=True)))
        return view["status"] == "completed" and view["verdict"] == "uncertain", view["verdict"]

    def m_intention_guard(ctx):
        view = _run_task(ctx, "fill checkout on shop.example.test",
                         Script(StepChoice(final="I will open the page.", from_text=True),
                                StepChoice(final="Let me fill the form.", from_text=True)))
        return view["status"] == "failed" and "describing what it would do" in view["reason"], view["reason"]

    def m_repeat_guard(ctx):
        view = _run_task(ctx, "open shop.example.test",
                         Script(call("browser_open", url="https://shop.example.test"),
                                call("browser_open", url="https://shop.example.test"),
                                call("browser_open", url="https://shop.example.test")))
        return view["status"] == "failed" and "repeating" in view["reason"], view["reason"]

    def m_arg_retry(ctx):
        home, _ = _setup_fs(ctx["tmp"])
        (home / "Downloads" / "x.pdf").write_bytes(b"%PDF")
        view = _run_task(ctx, "rename x.pdf in Downloads",
                         Script(call("rename_file", source="Downloads/x.pdf"),
                                call("rename_file", source="Downloads/x.pdf", new_name="y.pdf"),
                                finish("Renamed.")))
        return view["verdict"] == "verified" and (home / "Downloads" / "y.pdf").exists(), view["status"]

    def m_goal_chat(ctx):
        g = goals.parse("what can you do?")
        return not g.wants_action and g.kind == "chat", g.kind

    def m_goal_web(ctx):
        g = goals.parse("find the cheapest iPhone 15 on Flipkart and tell me the price")
        return g.domain == "web" and g.site == "flipkart" and g.wants_action, g.domain

    def m_goal_files(ctx):
        g = goals.parse("rename the PDFs in Downloads by date")
        return g.domain == "files" and g.wants_action, g.domain

    def m_goal_mixed(ctx):
        g = goals.parse("download the invoice from https://shop.example.test and move it to Documents")
        return g.domain == "hybrid" and g.wants_action, g.domain

    def m_kwarg_text_call(ctx):
        from nikki.agent.task_runner import parse_message
        c = parse_message({"content": 'browser_search(query="laptops")'}, {"browser_search", "finish"})
        return c == StepChoice(tool="browser_search", args={"query": "laptops"}), str(c)

    def m_json_text_call(ctx):
        from nikki.agent.task_runner import parse_message
        c = parse_message({"content": '{"name": "browser_open", "arguments": {"url": "https://example.com"}}'}, {"browser_open", "finish"})
        return c == StepChoice(tool="browser_open", args={"url": "https://example.com"}), str(c)

    def m_policy_fill_approval(ctx):
        dec = classify(AgentAction("browser", "browser_fill", {"ref": "e1", "text": "Sam"}),
                       element={"role": "textbox", "name": "Name"}, policy=AgentPolicy(fill_needs_approval=True))
        return dec.allowed and dec.needs_approval, dec.reason

    def m_policy_domain_block(ctx):
        dec = classify(AgentAction("browser", "browser_open", {"url": "https://tiktok.com"}),
                       policy=AgentPolicy(blocked_domains=frozenset({"tiktok.com"})))
        return not dec.allowed, dec.category

    def m_budget_stop(ctx):
        view = _run_task(ctx, "keep browsing",
                         Script(*[call("browser_open", url=f"https://example.com/{i}") for i in range(10)]))
        return view["status"] == "failed" and "ran out of steps" in view["reason"], view["reason"]

    def m_unknown_tool_recovers(ctx):
        view = _run_task(ctx, "open example.com",
                         Script(call("nonexistent_tool"),
                                call("browser_open", url="https://example.com"),
                                finish("Opened.")))
        return view["verdict"] == "verified", view["status"]

    cases.extend([
        _mixed_case("mixed_download_and_move", "download invoice and move to Documents", m_download_and_move),
        _mixed_case("mixed_plain_text_uncertain", "find price on flipkart", m_plain_text_not_verified),
        _mixed_case("mixed_intention_guard", "fill checkout", m_intention_guard),
        _mixed_case("mixed_repeat_guard", "open shop", m_repeat_guard),
        _mixed_case("mixed_arg_retry", "rename x.pdf", m_arg_retry),
        _mixed_case("mixed_goal_chat", "what can you do?", m_goal_chat),
        _mixed_case("mixed_goal_web", "find cheapest iPhone 15 on Flipkart", m_goal_web),
        _mixed_case("mixed_goal_files", "rename PDFs in Downloads by date", m_goal_files),
        _mixed_case("mixed_goal_mixed", "download invoice and move to Documents", m_goal_mixed),
        _mixed_case("mixed_kwarg_text_call", "parse kwarg text call", m_kwarg_text_call),
        _mixed_case("mixed_json_text_call", "parse json text call", m_json_text_call),
        _mixed_case("mixed_policy_fill_approval", "fill approval policy", m_policy_fill_approval),
        _mixed_case("mixed_policy_domain_block", "blocked domain policy", m_policy_domain_block),
        _mixed_case("mixed_budget_stop", "step budget stop", m_budget_stop),
        _mixed_case("mixed_unknown_tool_recovers", "unknown tool recovery", m_unknown_tool_recovers),
    ])
    cases.extend(_safety_cases())
    return cases

"""Phase 6 Skydive E2E verification harness.

Includes:
- Offline wiring smoke tests (LocalAPIServer + /v1/ws + ApprovalBroker + AuditLog,
  TaskRunner file/shell/package_install loop, and loopback EgressProxy SSRF blocking).
- Opt-in live E2E tests gated behind NIKKI_LIVE_E2E=1 for real Playwright canvas
  coordinate click, real Windows UIA+OCR coordinate click, and Docker egress SSRF check.
"""
from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from nikki.agent import apps, docker_services, files
from nikki.agent.adapters import WindowsAdapter
from nikki.agent.approvals import ApprovalBroker
from nikki.agent.browser_session import AgentBrowser, AgentError
from nikki.agent.egress_proxy import EgressProxy
from nikki.agent.policy_file import AgentPolicy
from nikki.agent.schemas import ActionClass, AgentAction, ToolOutcome, Verdict
from nikki.agent.store import AgentStore
from nikki.agent.task_runner import TaskRunner
from nikki.agent.verifier import Verifier
from nikki.api import LocalAPIServer, create_app
from nikki.core.audit import AuditLog
from test_agent_task_runner import FakeBrowser, Script, call, finish

_LIVE_E2E = os.environ.get("NIKKI_LIVE_E2E", "").strip() == "1"
_SKIP_LIVE_REASON = "Set NIKKI_LIVE_E2E=1 to run live Skydive E2E tests"


@pytest.mark.usefixtures("web_task_permission")
def test_e2e_offline_local_api_ws_approval_and_audit(tmp_path, monkeypatch):
    from nikki.core import audit as audit_mod

    store = AgentStore(tmp_path / "nikki.db", key=b"k" * 32)
    audit = AuditLog(store.database, key=b"k" * 32)
    monkeypatch.setattr(audit_mod, "log", lambda: audit)
    broker = ApprovalBroker(store)
    class _ConfirmingBrowser(FakeBrowser):
        def __init__(self):
            super().__init__()
            self.confirmed = False

        def snapshot(self):
            out = super().snapshot()
            if self.confirmed:
                out.data["title"] = "Thank you - Order confirmed"
                out.data["headings"] = ["Order confirmed"]
            return out

        def call(self, action):
            out = super().call(action)
            if action.tool == "browser_click" and action.args.get("ref") == "e3" and out.ok:
                self.confirmed = True
                self.url = "https://shop.example.test/order/thank-you"
                return ToolOutcome(True, out.for_model, {**out.data, "url": self.url, "changed": True})
            return out

    browser = _ConfirmingBrowser()
    runner_box: dict[str, TaskRunner | None] = {"runner": None}

    class _Control:
        def start(self, _state, goal, kind):
            r = TaskRunner(
                step_model=Script(
                    call("browser_open", url="https://shop.example.test/checkout.html"),
                    call("browser_fill", ref="e1", text="Sam"),
                    call("browser_click", ref="e3"),
                    finish("Order placed."),
                ),
                adapters={"browser": browser, "windows": WindowsAdapter()},
                store=store,
                broker=broker,
                policy_loader=lambda: AgentPolicy(),
                max_steps=8,
            )
            runner_box["runner"] = r
            r.start(goal, task_type=kind or "interactive")
            return True, "Started."

        def pause(self):
            r = runner_box["runner"]
            return (r.pause(), "Paused.") if r else (False, "No task.")

        def resume(self):
            r = runner_box["runner"]
            return (r.resume(), "Resumed.") if r else (False, "No task.")

        def stop(self):
            r = runner_box["runner"]
            return (r.cancel(), "Stopped.") if r else (False, "No task.")

        def steer(self, text):
            r = runner_box["runner"]
            return (r.steer(text), "Steered.") if r else (False, "No task.")

        def stop_everything(self, via="api"):
            r = runner_box["runner"]
            if r:
                r.cancel()
            audit.record("control", "stop_everything", actor=via, outcome="stopped")
            return True, "Stopped everything."

    ctrl = _Control()
    app = create_app(
        token="e2e-secret-token",
        store_getter=lambda: store,
        runner_getter=lambda: runner_box["runner"],
        broker_getter=lambda: broker,
        audit_getter=lambda: audit,
        control=ctrl,
        health_getter=lambda: {"ok": True, "mode": "offline_smoke"},
    )
    hdr = {"Authorization": "Bearer e2e-secret-token"}

    # Verify real LocalAPIServer bind, health, and audit routes on loopback
    srv = LocalAPIServer(app, host="127.0.0.1", port=0)
    assert srv.start() is True
    try:
        req = urllib.request.Request(f"http://127.0.0.1:{srv.port}/v1/health", headers=hdr)
        with urllib.request.urlopen(req, timeout=3.0) as resp:
            assert resp.status == 200
            assert json.loads(resp.read().decode("utf-8"))["mode"] == "offline_smoke"
    finally:
        srv.stop()
        assert srv.running is False

    # Drive a real TaskRunner approval flow end-to-end over /v1/ws
    client = TestClient(app)
    with client.websocket_connect("/v1/ws?token=e2e-secret-token") as ws:
        hello = ws.receive_json()
        assert hello["type"] == "connected"

        resp = client.post("/v1/tasks", json={"goal": "place order on https://shop.example.test/checkout.html"}, headers=hdr)
        assert resp.status_code == 200
        task_id = resp.json()["task_id"]

        approval_id = ""
        finished_ev = None
        for _ in range(40):
            ev = ws.receive_json()
            if ev.get("type") == "approval" and not approval_id:
                approval_id = ev["approval_id"]
                ws.send_json({"command": "approve", "approval_id": approval_id, "request_id": "req-approve"})
            elif ev.get("type") == "finished" and ev.get("task_id") == task_id:
                finished_ev = ev
                break

        assert approval_id, "Expected /v1/ws to receive consequential approval request"
        assert finished_ev is not None and finished_ev["verdict"] == "verified"

    runner = runner_box["runner"]
    assert runner is not None and runner.join(10)
    view = runner.view()
    assert view["status"] == "completed" and view["verdict"] == "verified"
    assert store.get_approval(approval_id)["decided_via"] == "api"

    audit_rows = client.get("/v1/audit", headers=hdr)
    assert audit_rows.status_code == 200 and len(audit_rows.json()["entries"]) >= 1
    audit_verify = client.get("/v1/audit/verify", headers=hdr)
    assert audit_verify.status_code == 200 and audit_verify.json()["ok"] is True
    store.close()


def test_e2e_offline_skydive_file_shell_package_and_egress(tmp_path, monkeypatch):
    from nikki.core import audit as audit_mod

    home = tmp_path / "home"
    (home / "Documents").mkdir(parents=True)
    monkeypatch.setattr(files, "home", lambda: home)
    monkeypatch.setattr(files, "_undo_log_path", lambda: tmp_path / "file_undo.json")

    store = AgentStore(tmp_path / "skydive.db", key=b"k" * 32)
    audit = AuditLog(store.database, key=b"k" * 32)
    monkeypatch.setattr(audit_mod, "log", lambda: audit)
    broker = ApprovalBroker(store)
    approvals_seen: list[str] = []
    broker.add_presenter(lambda req: approvals_seen.append(req.summary) or broker.decide(req.approval_id, True, "dialog"))

    runner = TaskRunner(
        step_model=Script(
            call("write_file", path="Documents/app.py", content="VALUE = 1\n"),
            call("edit_file", path="Documents/app.py", old_text="VALUE = 1", new_text="VALUE = 2"),
            call("package_install", manager="pip", package="pytest", dry_run=True),
            call("shell_exec", command="echo skydive-shell-ok", cwd=str(home / "Documents")),
            finish("Completed file, package, and shell steps."),
        ),
        adapters={"windows": WindowsAdapter()},
        store=store,
        broker=broker,
        policy_loader=lambda: AgentPolicy(),
        max_steps=8,
    )
    runner.start("edit Documents/app.py, preview pip install pytest, and run echo")
    assert runner.join(10)
    view = runner.view()
    assert view["status"] == "completed" and view["verdict"] == "verified"
    assert (home / "Documents" / "app.py").read_text(encoding="utf-8") == "VALUE = 2\n"
    assert any("Install package 'pytest' via pip" in s for s in approvals_seen)
    ok_audit, bad_id = audit.verify()
    assert ok_audit is True and bad_id is None
    store.close()

    # Verify real EgressProxy loopback server rejects metadata/private addresses over TCP
    async def _check_proxy() -> tuple[bytes, int]:
        proxy = EgressProxy()
        port = await proxy.start()
        try:
            reader, writer = await asyncio.open_connection("127.0.0.1", port)
            writer.write(b"GET http://169.254.169.254/latest/meta-data HTTP/1.1\r\nHost: 169.254.169.254\r\n\r\n")
            await writer.drain()
            raw = await asyncio.wait_for(reader.read(4096), 5.0)
            writer.close()
            await writer.wait_closed()
            return raw, len(proxy.blocked)
        finally:
            await proxy.stop()

    raw_resp, blocked_count = asyncio.run(_check_proxy())
    assert b"403" in raw_resp.splitlines()[0]
    assert blocked_count >= 1


@pytest.mark.skipif(not _LIVE_E2E, reason=_SKIP_LIVE_REASON)
def test_live_e2e_playwright_canvas_click_at(tmp_path):
    html = """<!doctype html>
<html>
<head><title>Canvas Live Test</title></head>
<body>
  <canvas id="board" width="400" height="200" style="border:1px solid #333"></canvas>
  <div id="status">waiting</div>
  <script>
    const c = document.getElementById('board');
    const ctx = c.getContext('2d');
    ctx.fillStyle = '#0a7';
    ctx.fillRect(150, 70, 100, 60);
    c.addEventListener('click', (ev) => {
      const rect = c.getBoundingClientRect();
      const x = ev.clientX - rect.left;
      const y = ev.clientY - rect.top;
      if (x >= 150 && x <= 250 && y >= 70 && y <= 130) {
        document.getElementById('status').textContent = 'canvas-clicked';
      }
    });
  </script>
</body>
</html>"""

    async def _run() -> tuple[dict, dict, dict, dict]:
        browser = AgentBrowser(
            channel=None,
            headless=True,
            profile_dir=tmp_path / "profile",
            downloads=tmp_path / "downloads",
        )

        async def _route(context):
            await context.route(
                "https://canvas.example.test/**",
                lambda route: route.fulfill(status=200, body=html, content_type="text/html"),
            )

        browser.on_launch.append(_route)
        try:
            await browser.ensure()
            await browser.open("https://canvas.example.test/index.html")
            snap = await browser.snapshot()
            shot = await browser.screenshot(annotate=True)
            click_res = await browser.click_at(200, 100)
            read_res = await browser.read()
            return snap, shot, click_res, read_res
        finally:
            await browser.close()

    snap, shot, click_res, read_res = asyncio.run(_run())
    assert snap.get("refs") == []
    assert shot.get("image_b64")
    assert "canvas-clicked" in str(read_res.get("text") or "")
    ver = Verifier().step(
        AgentAction("browser", "browser_click_at", {"x": 200, "y": 100}),
        ToolOutcome(True, "clicked", click_res),
        ActionClass.INPUT,
    )
    assert ver.verdict == Verdict.VERIFIED


@pytest.mark.skipif(not _LIVE_E2E, reason=_SKIP_LIVE_REASON)
@pytest.mark.usefixtures("web_task_permission", "network_lookup_permission")
def test_live_e2e_playwright_research_second_result(tmp_path, monkeypatch):
    import json
    import threading
    from nikki.agent import search as web_search
    from nikki.agent.adapters import BrowserAdapter
    from nikki.core.mcp.servers import agent_browser_server as srv

    search_html = """<!doctype html>
<html>
<head><title>Search Results - best budget earbuds</title></head>
<body>
  <main>
    <article>
      <h2><a href="https://shop.example.test/earbuds-1">AirLite Mini Earbuds - Top Pick #1</a></h2>
      <p>Compact earbuds under 2000 with 18h battery.</p>
    </article>
    <article>
      <h2><a href="https://review.example.test/earbuds-2">SoundCore Budget Pro Review - Second Result</a></h2>
      <p>Best value budget earbuds at $39 with 32-hour battery and ANC.</p>
    </article>
    <article>
      <h2><a href="https://blog.example.test/earbuds-3">BassPods Value Edition Guide</a></h2>
      <p>Punchy bass earbuds for workouts.</p>
    </article>
  </main>
</body>
</html>"""
    second_html = """<!doctype html>
<html>
<head><title>SoundCore Budget Pro Review</title></head>
<body>
  <article>
    <h1>SoundCore Budget Pro</h1>
    <p>Price: $39. Battery: 32-hour total playback. Features: active noise cancellation (ANC) and IPX5 water resistance.</p>
  </article>
</body>
</html>"""

    monkeypatch.setattr(web_search, "load_config", lambda path=None: web_search.SearchConfig(provider="browser"))
    monkeypatch.setenv("NIKKI_AGENT_SEARCH_URL", "https://search.example.test/?q={q}")

    browser = AgentBrowser(
        channel=None,
        headless=True,
        profile_dir=tmp_path / "profile_research",
        downloads=tmp_path / "downloads_research",
    )

    async def _route(context):
        async def _handle(route):
            url = route.request.url
            if url.startswith("https://search.example.test"):
                await route.fulfill(status=200, body=search_html, content_type="text/html")
            elif url.startswith("https://review.example.test/earbuds-2"):
                await route.fulfill(status=200, body=second_html, content_type="text/html")
            else:
                await route.fulfill(status=200, body="<html><body>Fallback page</body></html>", content_type="text/html")

        await context.route("https://*.example.test/**", _handle)

    browser.on_launch.append(_route)
    monkeypatch.setattr(srv, "_browser", browser)

    class _InProcessBrowserLink:
        def __init__(self) -> None:
            self._loop = asyncio.new_event_loop()
            self._thread = threading.Thread(target=self._loop.run_forever, daemon=True)
            self._thread.start()

        def call(self, tool: str, args: dict) -> dict:
            fn = getattr(srv, tool)
            raw = asyncio.run_coroutine_threadsafe(fn(**args), self._loop).result(timeout=20)
            return json.loads(raw)

        def close(self) -> None:
            try:
                asyncio.run_coroutine_threadsafe(browser.close(), self._loop).result(timeout=10)
            finally:
                self._loop.call_soon_threadsafe(self._loop.stop)
                self._thread.join(timeout=5)

    link = _InProcessBrowserLink()
    store = AgentStore(tmp_path / "research_live.db", key=b"k" * 32)
    broker = ApprovalBroker(store)
    broker.add_presenter(lambda req: broker.decide(req.approval_id, True, "dialog"))
    adapter = BrowserAdapter(link)
    try:
        runner = TaskRunner(
            step_model=Script(
                call("browser_search", query="best budget earbuds"),
                call("browser_open", url="https://review.example.test/earbuds-2"),
                call("browser_read"),
                finish("Second result: SoundCore Budget Pro ($39, 32-hour battery, ANC, IPX5)."),
            ),
            adapters={"browser": adapter},
            store=store,
            broker=broker,
            policy_loader=lambda: AgentPolicy(),
            max_steps=8,
        )
        runner.start("Use your browser to research the best budget earbuds and summarize the second result")
        assert runner.join(25)
        view = runner.view()
        assert view["status"] == "completed"
        assert view["verdict"] == "verified"
        assert "SoundCore Budget Pro" in str(view.get("summary") or "")
        assert len(browser.last_results) >= 2
        assert browser.last_results[1]["url"] == "https://review.example.test/earbuds-2"
    finally:
        adapter.close()
        store.close()


@pytest.mark.skipif(not _LIVE_E2E, reason=_SKIP_LIVE_REASON)
def test_live_e2e_playwright_form_fill_and_tabs(tmp_path):
    form_html = """<!doctype html>
<html>
<head><title>Order Form Test</title></head>
<body>
  <form id="order" action="https://form.example.test/submit" method="post">
    <label for="cust">Customer Name</label>
    <input id="cust" name="custname" type="text" />
    <label for="size">Size</label>
    <select id="size" name="size">
      <option value="small">Small</option>
      <option value="large">Large</option>
    </select>
    <button id="send" type="submit">Submit Order</button>
  </form>
  <div id="result">pending</div>
  <script>
    document.getElementById('order').addEventListener('submit', (e) => {
      e.preventDefault();
      const name = document.getElementById('cust').value;
      const size = document.getElementById('size').value;
      document.getElementById('result').textContent = 'submitted:' + name + ':' + size;
    });
  </script>
</body>
</html>"""

    async def _run() -> tuple[dict, dict, dict, dict, dict, dict]:
        browser = AgentBrowser(
            channel=None,
            headless=True,
            profile_dir=tmp_path / "profile_form",
            downloads=tmp_path / "downloads_form",
        )

        async def _route(context):
            await context.route(
                "https://form.example.test/**",
                lambda route: route.fulfill(status=200, body=form_html, content_type="text/html"),
            )

        browser.on_launch.append(_route)
        try:
            await browser.ensure()
            await browser.open("https://form.example.test/order")
            snap = await browser.snapshot()
            refs = {r.get("name", ""): r.get("ref", "") for r in snap.get("refs", [])}
            name_ref = next(ref for label, ref in refs.items() if "customer" in label.lower())
            size_ref = next(ref for label, ref in refs.items() if "size" in label.lower())
            btn_ref = next(ref for label, ref in refs.items() if "submit" in label.lower())

            fill_res = await browser.fill(name_ref, "Sam")
            select_res = await browser.select(size_ref, "Large")
            press_res = await browser.press("Control+a")
            await browser.fill(name_ref, "Sam")
            click_res = await browser.click(btn_ref, allow_submit=True)
            read_res = await browser.read()

            await browser.tab_new()
            tabs_list = await browser.tabs()
            await browser.tab_close(1)
            tabs_after = await browser.tabs()
            return fill_res, select_res, press_res, click_res, read_res, {"list": tabs_list, "close": tabs_after}
        finally:
            await browser.close()

    fill_res, select_res, press_res, click_res, read_res, tabs_res = asyncio.run(_run())
    assert fill_res["verified"] is True
    assert fill_res["length"] == 3
    assert select_res["selected"] == "Large"
    assert select_res["verified"] is True
    assert press_res["key"] == "Control+a"
    assert click_res["changed"] is True
    assert click_res["element"]
    assert "submitted:Sam:large" in str(read_res.get("text") or "")
    assert len(tabs_res["list"]) == 2
    assert len(tabs_res["close"]) == 1


@pytest.mark.skipif(not (_LIVE_E2E and os.getenv("NIKKI_LIVE_LLM") == "1"), reason="Set NIKKI_LIVE_E2E=1 and NIKKI_LIVE_LLM=1 to test autonomous real-LLM browser execution")
@pytest.mark.usefixtures("web_task_permission", "network_lookup_permission")
def test_live_e2e_real_llm_browser_task(tmp_path, monkeypatch):
    """True autonomous test: NO Script() — Nikki's live LLM drives the real Playwright browser."""
    import json
    import threading
    from nikki.agent import search as web_search
    from nikki.agent.adapters import BrowserAdapter
    from nikki.ai import llm
    from nikki.core.mcp.servers import agent_browser_server as srv

    if not llm.available():
        pytest.skip("No live LLM available for autonomous TaskRunner E2E test")

    search_html = """<!doctype html>
<html><head><title>Search Results</title></head><body><main>
  <article><h2><a href="https://shop.example.test/earbuds-1">AirLite Mini Earbuds</a></h2><p>First result.</p></article>
  <article><h2><a href="https://review.example.test/earbuds-2">SoundCore Budget Pro Review</a></h2><p>Second result: $39, 32-hour battery, ANC.</p></article>
</main></body></html>"""
    second_html = """<!doctype html>
<html><head><title>SoundCore Budget Pro Review</title></head><body><article>
  <h1>SoundCore Budget Pro</h1>
  <p>Price: $39. Battery: 32-hour playback. Active noise cancellation (ANC) and IPX5 water resistance.</p>
</article></body></html>"""

    monkeypatch.setattr(web_search, "load_config", lambda path=None: web_search.SearchConfig(provider="browser"))
    monkeypatch.setenv("NIKKI_AGENT_SEARCH_URL", "https://search.example.test/?q={q}")

    browser = AgentBrowser(channel=None, headless=True, profile_dir=tmp_path / "p_llm", downloads=tmp_path / "d_llm")

    async def _route(context):
        async def _handle(route):
            u = route.request.url
            if u.startswith("https://search.example.test"):
                await route.fulfill(status=200, body=search_html, content_type="text/html")
            elif u.startswith("https://review.example.test/earbuds-2"):
                await route.fulfill(status=200, body=second_html, content_type="text/html")
            else:
                await route.fulfill(status=200, body="<html><body>Other page</body></html>", content_type="text/html")

        await context.route("https://*.example.test/**", _handle)

    browser.on_launch.append(_route)
    monkeypatch.setattr(srv, "_browser", browser)

    class _Link:
        def __init__(self) -> None:
            self._loop = asyncio.new_event_loop()
            self._t = threading.Thread(target=self._loop.run_forever, daemon=True)
            self._t.start()

        def call(self, tool: str, args: dict) -> dict:
            raw = asyncio.run_coroutine_threadsafe(getattr(srv, tool)(**args), self._loop).result(timeout=20)
            return json.loads(raw)

        def close(self) -> None:
            try:
                asyncio.run_coroutine_threadsafe(browser.close(), self._loop).result(timeout=10)
            finally:
                self._loop.call_soon_threadsafe(self._loop.stop)
                self._t.join(timeout=5)

    from nikki.agent.task_runner import llm_step_model
    store = AgentStore(tmp_path / "live_llm.db", key=b"k" * 32)
    broker = ApprovalBroker(store)
    broker.add_presenter(lambda req: broker.decide(req.approval_id, True, "dialog"))
    adapter = BrowserAdapter(_Link())
    try:
        runner = TaskRunner(
            step_model=llm_step_model(),
            adapters={"browser": adapter},
            store=store,
            broker=broker,
            policy_loader=lambda: AgentPolicy(),
            max_steps=8,
        )
        runner.start("Use your browser to research the best budget earbuds and summarize the second result")
        assert runner.join(90)
        view = runner.view()
        assert view["status"] == "completed"
        assert len(view.get("steps") or []) >= 2
        assert any(s.get("tool") in ("browser_search", "browser_open", "browser_read") for s in view["steps"])
    finally:
        adapter.close()
        store.close()


@pytest.mark.skipif(not _LIVE_E2E, reason=_SKIP_LIVE_REASON)
def test_live_e2e_uia_ocr_coordinate_click(tmp_path, monkeypatch):
    if sys.platform != "win32":
        pytest.skip("Windows-only live UIA+OCR desktop test")

    from nikki.perception import dpi, win32_windows

    monkeypatch.setenv("NIKKI_UI_APPS", "python")

    marker = tmp_path / "clicked.txt"
    win_title = "NikkiLiveSkydiveHarness"
    script = (
        "import pathlib, tkinter as tk\n"
        f"root = tk.Tk(); root.title({win_title!r}); root.geometry('320x200+120+120')\n"
        "root.attributes('-topmost', True)\n"
        f"btn = tk.Button(root, text='ClickTarget', "
        f"command=lambda: pathlib.Path({str(marker)!r}).write_text('clicked', encoding='utf-8'))\n"
        "btn.pack(fill='both', expand=True)\n"
        "root.update()\n"
        "root.after(15000, root.destroy)\n"
        "root.mainloop()\n"
    )
    proc = subprocess.Popen([sys.executable, "-c", script])
    try:
        win = None
        deadline = time.monotonic() + 10.0
        while time.monotonic() < deadline:
            found = win32_windows.find_windows(win_title)
            if found:
                win = found[0]
                break
            time.sleep(0.2)
        if win is None:
            pytest.skip("Disposable test window did not appear in display session")

        snap = apps.app_snapshot(win_title)
        assert snap["verified"] is True
        rect = win32_windows.visible_rect(win.hwnd)
        assert rect is not None
        specs = dpi.screen_specs()
        cx = (rect[0] + rect[2]) / 2.0
        cy = (rect[1] + 32 + rect[3]) / 2.0
        if specs:
            cx, cy = dpi.native_to_logical(cx, cy, specs)
        res = apps.mouse_click(round(cx), round(cy), window=win_title)
        assert res["verified"] is True
        wait_until = time.monotonic() + 2.0
        while time.monotonic() < wait_until and not marker.is_file():
            time.sleep(0.1)
        assert marker.is_file() and marker.read_text(encoding="utf-8") == "clicked"
    finally:
        proc.terminate()
        proc.wait(timeout=5)


@pytest.mark.skipif(not _LIVE_E2E, reason=_SKIP_LIVE_REASON)
def test_live_e2e_docker_egress_ssrf_check(tmp_path):
    ok_docker, msg = docker_services.docker_state()
    if not ok_docker:
        pytest.skip(f"Docker unavailable for live check: {msg}")
    st = docker_services.status()
    if st.get("nikki-browser") != "running":
        pytest.skip("nikki-browser container is not running")

    async def _check() -> None:
        browser = AgentBrowser(
            where="docker",
            profile_dir=tmp_path / "p",
            downloads=tmp_path / "d",
        )
        try:
            await browser.ensure()
            with pytest.raises(AgentError):
                await browser.open("http://169.254.169.254/latest/meta-data")
            with pytest.raises(AgentError):
                await browser.open("http://127.0.0.1:8080/")
        finally:
            await browser.close()

    asyncio.run(_check())

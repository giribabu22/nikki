from __future__ import annotations

import pytest

from agent_harness import BASE, Harness
from nikki.agent.schemas import ActionClass, AgentAction, ToolOutcome, Verdict
from nikki.agent.verifier import Verifier, page_signals, same_site, speech_for


def act(tool, **args):
    return AgentAction("browser", tool, args)


def ok(**data):
    return ToolOutcome(True, "ok", data)


@pytest.fixture
def h(tmp_path):
    harness = Harness(tmp_path)
    yield harness
    harness.close()


@pytest.fixture
def v(tmp_path):
    return Verifier(downloads=tmp_path / "NikkiDownloads")


def test_failed_tool_is_failed(v):
    out = v.step(act("browser_click", ref="e1"), ToolOutcome(False, "nope", {}, "click_failed"), ActionClass.INPUT)
    assert out.verdict == Verdict.FAILED and out.evidence == "click_failed"


@pytest.mark.parametrize("target,final,verdict", [
    ("example.com/pricing", "https://www.example.com/pricing", Verdict.VERIFIED),
    ("https://shop.example.test", "https://shop.example.test/index.html", Verdict.VERIFIED),
    ("https://example.com", "https://accounts.other.test/login", Verdict.FAILED),
])
def test_open_checks_the_final_host(v, target, final, verdict):
    assert v.step(act("browser_open", url=target), ok(url=final), ActionClass.NAVIGATE).verdict == verdict


def test_same_site_rules():
    assert same_site("https://example.com", "https://m.example.com")
    assert not same_site("https://example.com", "https://notexample.com")
    assert not same_site("https://example.com", "")


def test_fill_and_select_need_the_field_to_show_it(v):
    assert v.step(act("browser_fill", ref="e1", text="x"), ok(verified=True), ActionClass.INPUT).verdict == Verdict.VERIFIED
    assert v.step(act("browser_fill", ref="e1", text="x"), ok(verified=False), ActionClass.INPUT).verdict == Verdict.FAILED
    assert v.step(act("browser_select", ref="e2", option="Japan"), ok(verified=True), ActionClass.INPUT).verdict == Verdict.VERIFIED


def test_plain_click_is_verified_only_by_a_visible_change(v):
    assert v.step(act("browser_click", ref="e1"), ok(changed=True), ActionClass.INPUT).verdict == Verdict.VERIFIED
    assert v.step(act("browser_click", ref="e1"), ok(changed=False), ActionClass.INPUT).verdict == Verdict.UNCERTAIN


def test_consequential_click_needs_a_success_signal_and_no_error(v):
    good = {"url": "https://x.test/order/thank-you", "title": "Order", "headings": [], "alerts": []}
    bad = {"url": "https://x.test/checkout", "title": "Checkout", "headings": ["Checkout"],
           "alerts": ["Your card was declined."], "invalid": 1}
    silent = {"url": "https://x.test/checkout", "title": "Checkout", "headings": ["Checkout"], "alerts": []}
    click = act("browser_click", ref="e3")
    assert v.step(click, ok(changed=True), ActionClass.CONSEQUENTIAL, good).verdict == Verdict.VERIFIED
    assert v.step(click, ok(changed=True), ActionClass.CONSEQUENTIAL, bad).verdict == Verdict.UNCERTAIN
    assert v.step(click, ok(changed=True), ActionClass.CONSEQUENTIAL, silent).verdict == Verdict.UNCERTAIN
    assert v.step(click, ok(changed=True), ActionClass.CONSEQUENTIAL, None).verdict == Verdict.UNCERTAIN


def test_success_words_with_an_error_alert_stay_uncertain():
    good, bad = page_signals({"title": "Thank you", "alerts": ["Something failed, try again"]})
    assert good and bad


def test_download_must_be_a_real_file_in_nikki_downloads(v, tmp_path):
    folder = tmp_path / "NikkiDownloads"
    folder.mkdir()
    (folder / "report.txt").write_text("hello", encoding="utf-8")
    (folder / "empty.txt").write_bytes(b"")
    elsewhere = tmp_path / "other.txt"
    elsewhere.write_text("x", encoding="utf-8")
    dl = act("browser_download", ref="e1")
    assert v.step(dl, ok(path=str(folder / "report.txt")), ActionClass.CONSEQUENTIAL).verdict == Verdict.VERIFIED
    assert v.step(dl, ok(path=str(folder / "empty.txt")), ActionClass.CONSEQUENTIAL).verdict == Verdict.FAILED
    assert v.step(dl, ok(path=str(elsewhere)), ActionClass.CONSEQUENTIAL).verdict == Verdict.FAILED
    assert v.step(dl, ok(path=str(folder / "gone.txt")), ActionClass.CONSEQUENTIAL).verdict == Verdict.FAILED


def test_move_file_checks_destination_source_and_size(tmp_path, monkeypatch):
    from nikki.agent import files

    home = tmp_path / "home"
    downloads = home / "Downloads" / "NikkiDownloads"
    downloads.mkdir(parents=True)
    monkeypatch.setenv("NIKKI_AGENT_DOWNLOADS_DIR", str(downloads))
    monkeypatch.setattr(files, "home", lambda: home)
    v = Verifier(downloads=downloads)
    src = downloads / "invoice.pdf"
    src.write_bytes(b"%PDF-1.4 data")
    move = AgentAction("windows", "move_file", {"source": "invoice.pdf", "destination": "Documents/Invoices"})
    before = v.before(move)
    assert before == {"size": len(b"%PDF-1.4 data")}
    data = files.move_file("invoice.pdf", "Documents/Invoices")
    assert v.step(move, ok(**data), ActionClass.INPUT, None, before).verdict == Verdict.VERIFIED
    src.write_bytes(b"again")
    assert v.step(move, ok(**data), ActionClass.INPUT, None, before).verdict == Verdict.FAILED
    src.unlink()
    (home / "Documents" / "Invoices" / "invoice.pdf").write_bytes(b"x")
    assert v.step(move, ok(**data), ActionClass.INPUT, None, before).verdict == Verdict.FAILED


def test_task_verdict_uses_the_last_try_of_each_change(v):
    steps = [
        {"index": 1, "tool": "browser_open", "brief": "open(url=x)", "class": "navigate", "verdict": "verified"},
        {"index": 2, "tool": "browser_fill", "brief": "fill(ref=e1)", "class": "input", "verdict": "failed", "summary": "x"},
        {"index": 3, "tool": "browser_fill", "brief": "fill(ref=e1)", "class": "input", "verdict": "verified", "summary": "x"},
        {"index": 4, "tool": "browser_click", "brief": "click(ref=e3)", "class": "consequential", "verdict": None,
         "summary": "You said no"},
    ]
    assert v.task(steps, True).verdict == Verdict.VERIFIED
    steps.append({"index": 5, "tool": "browser_click", "brief": "click(ref=e4)", "class": "input", "verdict": "uncertain",
                  "summary": "Clicked 'More'."})
    out = v.task(steps, True)
    assert out.verdict == Verdict.UNCERTAIN and "step 5" in out.evidence
    assert v.task(steps, False).verdict == Verdict.FAILED


@pytest.mark.parametrize("status,verdict", [
    ("completed", "verified"), ("completed", "uncertain"), ("failed", "failed"), ("cancelled", "failed"),
])
def test_done_is_said_only_when_verified(status, verdict):
    line = speech_for(status, verdict, "I couldn't confirm step 2")
    assert ("done" in line.lower()) == (status == "completed" and verdict == "verified")


def _snapshot_after(h, url, fill=None, button=""):
    h.run(h.browser.open(url))
    snap = h.run(h.browser.snapshot())
    refs = {r["name"]: r["ref"] for r in snap["refs"]}
    if fill:
        h.run(h.browser.fill(refs[fill[0]], fill[1]))
    h.run(h.browser.click(refs[button]))
    return h.run(h.browser.snapshot())


def test_real_order_confirmation_page_is_verified(h, v):
    page = _snapshot_after(h, f"{BASE}/checkout.html", ("Full name", "Prem"), "Place order")
    out = v.step(act("browser_click", ref="e9"), ok(changed=True), ActionClass.CONSEQUENTIAL, page)
    assert out.verdict == Verdict.VERIFIED, out.evidence


def test_real_in_page_success_message_is_verified(h, v):
    page = _snapshot_after(h, f"{BASE}/contact.html", ("Message", "Hello"), "Send message")
    assert "Your message has been sent." in page["alerts"]
    out = v.step(act("browser_click", ref="e2"), ok(changed=True), ActionClass.CONSEQUENTIAL, page)
    assert out.verdict == Verdict.VERIFIED, out.evidence


def test_real_form_error_is_not_verified(h, v):
    page = _snapshot_after(h, f"{BASE}/signup.html", None, "Create account")
    assert page["invalid"] == 1 and "Alerts: Email is required." in page["text"]
    out = v.step(act("browser_click", ref="e2"), ok(changed=True), ActionClass.CONSEQUENTIAL, page)
    assert out.verdict == Verdict.UNCERTAIN and "problem" in out.evidence


def test_user_browser_tools_are_verified(v):
    def uact(tool, **args):
        return AgentAction("user_browser", tool, args)

    assert v.step(uact("mybrowser_snapshot"), ok(url="https://mail.example.com", has_page=True), ActionClass.READ).verdict == Verdict.VERIFIED
    assert v.step(uact("mybrowser_navigate", url="mail.example.com"), ok(url="https://mail.example.com/inbox"), ActionClass.NAVIGATE).verdict == Verdict.VERIFIED
    assert v.step(uact("mybrowser_navigate", url="mail.example.com"), ok(url="https://other.test"), ActionClass.NAVIGATE).verdict == Verdict.FAILED
    assert v.step(uact("mybrowser_back"), ok(url="https://mail.example.com"), ActionClass.NAVIGATE).verdict == Verdict.VERIFIED
    assert v.step(uact("mybrowser_tabs", action="list"), ok(), ActionClass.READ).verdict == Verdict.VERIFIED
    assert v.step(uact("mybrowser_tabs", action="select", index=1), ok(url="https://mail.example.com"), ActionClass.NAVIGATE).verdict == Verdict.VERIFIED
    assert v.step(uact("mybrowser_type", ref="e5", text="hi"), ok(changed=True), ActionClass.INPUT).verdict == Verdict.UNCERTAIN
    assert v.step(uact("mybrowser_type", ref="e5", text="hi"), ok(verified=True), ActionClass.INPUT).verdict == Verdict.VERIFIED
    assert v.step(uact("mybrowser_click", ref="e6"), ok(changed=True), ActionClass.INPUT).verdict == Verdict.VERIFIED
    assert v.step(uact("mybrowser_click", ref="e6"), ok(changed=False), ActionClass.INPUT).verdict == Verdict.UNCERTAIN
    assert v.step(
        uact("mybrowser_click", ref="e7"),
        ok(changed=True, url="https://mail.example.com/sent", title="Sent"),
        ActionClass.CONSEQUENTIAL,
    ).verdict == Verdict.VERIFIED
    assert v.step(uact("mybrowser_press", key="Tab"), ok(changed=False), ActionClass.INPUT).verdict == Verdict.VERIFIED
    assert v.step(uact("mybrowser_press", key="Enter"), ok(changed=True), ActionClass.INPUT).verdict == Verdict.VERIFIED


def test_scroll_hover_wait_and_windows_tools_are_verified(v):
    assert v.step(act("browser_scroll", direction="down"), ok(direction="down", changed=True), ActionClass.INPUT).verdict == Verdict.VERIFIED
    assert v.step(act("browser_scroll", direction="down"), ok(direction="down", changed=False), ActionClass.INPUT).verdict == Verdict.UNCERTAIN
    assert v.step(act("browser_hover", ref="e1"), ok(changed=True), ActionClass.INPUT).verdict == Verdict.VERIFIED
    assert v.step(act("browser_hover", ref="e1"), ok(changed=False), ActionClass.INPUT).verdict == Verdict.UNCERTAIN
    assert v.step(act("browser_wait", text="Loaded"), ok(matched=True, waited_for="Loaded"), ActionClass.READ).verdict == Verdict.VERIFIED
    assert v.step(act("browser_wait", text="Loaded"), ok(matched=False), ActionClass.READ).verdict == Verdict.FAILED

    def wact(tool, **args):
        return AgentAction("windows", tool, args)

    assert v.step(wact("list_windows"), ok(windows=["notepad"]), ActionClass.READ).verdict == Verdict.VERIFIED
    assert v.step(wact("app_inspect", window="notepad"), ok(summary="Editor"), ActionClass.READ).verdict == Verdict.VERIFIED
    assert v.step(wact("window_manage", app="notepad", action="snap", side="left"), ok(app="notepad", action="snap"), ActionClass.NAVIGATE).verdict == Verdict.UNCERTAIN
    assert v.step(wact("app_hotkey", window="notepad", keys=["ctrl", "s"]), ok(window="notepad", sent=True), ActionClass.INPUT).verdict == Verdict.UNCERTAIN
    assert v.step(wact("app_send_keys", window="notepad", text="hello"), ok(window="notepad", sent=True), ActionClass.INPUT).verdict == Verdict.UNCERTAIN
    assert v.step(wact("app_send_keys", window="notepad", text="hello"), ok(window="notepad", sent=False), ActionClass.INPUT).verdict == Verdict.FAILED


def test_browser_screenshot_verification(v):
    assert v.step(act("browser_screenshot"), ok(image_b64="AAAA", mime_type="image/jpeg"), ActionClass.READ).verdict == Verdict.VERIFIED
    assert v.step(act("browser_screenshot"), ok(image_b64=""), ActionClass.READ).verdict == Verdict.FAILED
    assert v.step(act("browser_screenshot"), ToolOutcome(False, "nope", {}, "screenshot_failed"), ActionClass.READ).verdict == Verdict.FAILED


def test_app_hotkey_and_send_keys_honor_verified_flag(v):
    def wact(tool, **args):
        return AgentAction("windows", tool, args)

    res_ok = v.step(
        wact("app_hotkey", window="notepad", keys=["ctrl", "c"]),
        ok(window="notepad", verified=True, evidence="Clipboard contents changed."),
        ActionClass.CONSEQUENTIAL,
    )
    assert res_ok.verdict == Verdict.VERIFIED
    assert "Clipboard contents" in res_ok.evidence

    res_unverified = v.step(
        wact("app_hotkey", window="notepad", keys=["ctrl", "c"]),
        ok(window="notepad", verified=False, evidence="No observable UI state change."),
        ActionClass.CONSEQUENTIAL,
    )
    assert res_unverified.verdict == Verdict.UNCERTAIN
    assert "No observable UI state change" in res_unverified.evidence

    res_keys_unverified = v.step(
        wact("app_send_keys", window="notepad", text="hello"),
        ok(window="notepad", length=5, verified=False, evidence="No observable UI state change."),
        ActionClass.INPUT,
    )
    assert res_keys_unverified.verdict == Verdict.UNCERTAIN
    assert "No observable UI state change" in res_keys_unverified.evidence

    # Missing verified and missing sent=True must NOT blindly verify
    assert v.step(
        wact("app_hotkey", window="notepad", keys=["ctrl", "s"]),
        ok(window="notepad", keys=["ctrl", "s"]),
        ActionClass.CONSEQUENTIAL,
    ).verdict == Verdict.UNCERTAIN
    assert v.step(
        wact("app_send_keys", window="notepad", text="hello"),
        ok(window="notepad", length=5),
        ActionClass.INPUT,
    ).verdict == Verdict.UNCERTAIN


def test_mouse_tools_verification(v):
    def wact(tool, **args):
        return AgentAction("windows", tool, args)

    assert v.step(wact("mouse_click", x=10, y=20), ok(x=10, y=20, verified=True), ActionClass.INPUT).verdict == Verdict.VERIFIED
    assert v.step(wact("mouse_double_click", x=10, y=20), ok(x=10, y=20, verified=True), ActionClass.INPUT).verdict == Verdict.VERIFIED
    assert v.step(wact("mouse_drag", x1=1, y1=2, x2=3, y2=4), ok(x1=1, y1=2, x2=3, y2=4, verified=True), ActionClass.INPUT).verdict == Verdict.VERIFIED
    assert v.step(wact("mouse_scroll", x=10, y=20, delta=-3), ok(x=10, y=20, delta=-3, verified=True), ActionClass.INPUT).verdict == Verdict.VERIFIED

    assert v.step(wact("mouse_click", x=10, y=20), ok(verified=False, evidence="no change"), ActionClass.INPUT).verdict == Verdict.UNCERTAIN
    assert v.step(wact("mouse_drag", x1=1, y1=2, x2=3, y2=4), ok(), ActionClass.INPUT).verdict == Verdict.UNCERTAIN
    assert v.step(wact("mouse_scroll", x=10, y=20, delta=-3), ToolOutcome(False, "blocked", {}, "blocked"), ActionClass.INPUT).verdict == Verdict.FAILED


@pytest.mark.parametrize("adapter", ["windows", "files"])
def test_write_and_edit_file_verification(v, adapter):
    w_act = AgentAction(adapter, "write_file", {"path": "Documents/a.txt", "content": "hi"})
    assert v.step(w_act, ok(path="Documents/a.txt", file="a.txt", verified=True), ActionClass.INPUT).verdict == Verdict.VERIFIED
    assert v.step(w_act, ok(path="Documents/a.txt", file="a.txt", verified=False), ActionClass.INPUT).verdict == Verdict.FAILED
    assert v.step(w_act, ok(path="Documents/a.txt", file="a.txt"), ActionClass.INPUT).verdict == Verdict.UNCERTAIN

    e_act = AgentAction(adapter, "edit_file", {"path": "Documents/a.txt", "old_text": "a", "new_text": "b"})
    assert v.step(e_act, ok(file="a.txt", replacements=1, verified=True), ActionClass.CONSEQUENTIAL).verdict == Verdict.VERIFIED
    assert v.step(e_act, ok(file="a.txt", replacements=0, verified=True), ActionClass.CONSEQUENTIAL).verdict == Verdict.FAILED
    assert v.step(e_act, ok(file="a.txt", verified=False), ActionClass.CONSEQUENTIAL).verdict == Verdict.FAILED


@pytest.mark.parametrize("adapter", ["windows", "shell"])
def test_shell_exec_verification(v, adapter):
    s_act = AgentAction(adapter, "shell_exec", {"command": "pytest"})
    assert v.step(s_act, ok(exit_code=0, timed_out=False, verified=True), ActionClass.SYSTEM).verdict == Verdict.VERIFIED
    assert v.step(s_act, ok(exit_code=2, timed_out=False, verified=False, error="exit 2"), ActionClass.SYSTEM).verdict == Verdict.FAILED
    assert v.step(s_act, ok(exit_code=0, timed_out=True, verified=False, error="timed out"), ActionClass.SYSTEM).verdict == Verdict.FAILED
    assert v.step(s_act, ok(exit_code=0, timed_out=False, verified=False), ActionClass.SYSTEM).verdict == Verdict.UNCERTAIN
    assert v.step(s_act, ok(exit_code=0, timed_out=False), ActionClass.SYSTEM).verdict == Verdict.UNCERTAIN
    assert v.step(s_act, ok(timed_out=False, verified=True), ActionClass.SYSTEM).verdict == Verdict.UNCERTAIN
    assert v.step(s_act, ToolOutcome(False, "fail", {"exit_code": 1}, "exit_code_1"), ActionClass.SYSTEM).verdict == Verdict.FAILED


def test_app_snapshot_and_screenshot_verification(v):
    snap_act = AgentAction("windows", "app_snapshot", {"window": "Notepad"})
    assert v.step(snap_act, ok(foreground_app="notepad", controls_summary="- Edit: Text", verified=True), ActionClass.READ).verdict == Verdict.VERIFIED
    assert v.step(snap_act, ok(controls_summary="- Edit: Text"), ActionClass.READ).verdict == Verdict.VERIFIED
    assert v.step(snap_act, ok(verified=False, evidence="window disappeared"), ActionClass.READ).verdict == Verdict.UNCERTAIN
    assert v.step(snap_act, ok(), ActionClass.READ).verdict == Verdict.UNCERTAIN

    shot_act = AgentAction("windows", "app_screenshot", {"window": "Notepad"})
    assert v.step(shot_act, ok(screenshot_b64="AAAA", verified=True), ActionClass.READ).verdict == Verdict.VERIFIED
    assert v.step(shot_act, ok(screenshot_b64="", verified=False), ActionClass.READ).verdict == Verdict.FAILED
    assert v.step(shot_act, ok(screenshot_b64=""), ActionClass.READ).verdict == Verdict.FAILED
    assert v.step(shot_act, ok(), ActionClass.READ).verdict == Verdict.UNCERTAIN


def test_phase2_browser_and_user_browser_verifications(v):
    good = {"url": "https://x.test/order/thank-you", "title": "Order", "headings": [], "alerts": []}
    for tool, args in (
        ("browser_click_at", {"x": 100, "y": 200}),
        ("browser_double_click", {"ref": "e1"}),
        ("browser_right_click", {"ref": "e1"}),
    ):
        assert v.step(act(tool, **args), ok(changed=True), ActionClass.INPUT).verdict == Verdict.VERIFIED
        assert v.step(act(tool, **args), ok(changed=False), ActionClass.INPUT).verdict == Verdict.UNCERTAIN
        assert v.step(act(tool, **args), ok(changed=True), ActionClass.CONSEQUENTIAL, good).verdict == Verdict.VERIFIED
        assert v.step(act(tool, **args), ok(changed=True), ActionClass.CONSEQUENTIAL, None).verdict == Verdict.UNCERTAIN

    assert v.step(act("browser_drag", x1=1, y1=2, x2=3, y2=4), ok(x1=1, y1=2, x2=3, y2=4, changed=True), ActionClass.INPUT).verdict == Verdict.VERIFIED
    assert v.step(act("browser_drag", x1=1, y1=2, x2=3, y2=4), ok(changed=False), ActionClass.INPUT).verdict == Verdict.UNCERTAIN

    def uact(tool, **args):
        return AgentAction("user_browser", tool, args)

    assert v.step(uact("mybrowser_screenshot"), ok(image_b64="AAAA"), ActionClass.READ).verdict == Verdict.VERIFIED
    assert v.step(uact("mybrowser_screenshot"), ok(image_b64=""), ActionClass.READ).verdict == Verdict.FAILED
    assert v.step(uact("mybrowser_select", ref="e12", option="Work"), ok(selected="Work", verified=True), ActionClass.INPUT).verdict == Verdict.VERIFIED
    assert v.step(uact("mybrowser_select", ref="e12", option="Work"), ok(verified=False), ActionClass.INPUT).verdict == Verdict.FAILED
    assert v.step(uact("mybrowser_scroll", direction="down"), ok(direction="down", changed=True), ActionClass.NAVIGATE).verdict == Verdict.VERIFIED
    assert v.step(uact("mybrowser_scroll", direction="down"), ok(direction="down", changed=False), ActionClass.NAVIGATE).verdict == Verdict.UNCERTAIN
    assert v.step(uact("mybrowser_hover", ref="e6"), ok(changed=True), ActionClass.NAVIGATE).verdict == Verdict.VERIFIED
    assert v.step(uact("mybrowser_hover", ref="e6"), ok(changed=False), ActionClass.NAVIGATE).verdict == Verdict.UNCERTAIN
    assert v.step(uact("mybrowser_wait", text="Loaded"), ok(matched=True, waited_for="Loaded"), ActionClass.READ).verdict == Verdict.VERIFIED
    assert v.step(uact("mybrowser_wait", text="Loaded"), ok(matched=False), ActionClass.READ).verdict == Verdict.FAILED
    assert v.step(uact("mybrowser_press", key="Shift+Tab"), ok(changed=False), ActionClass.INPUT).verdict == Verdict.VERIFIED


@pytest.mark.parametrize("adapter", ["windows", "apps"])
def test_package_install_verification(v, adapter):
    act_pkg = AgentAction(adapter, "package_install", {"manager": "pip", "package": "pytest"})
    assert v.step(act_pkg, ok(manager="pip", package="pytest", exit_code=0, timed_out=False, verified=True), ActionClass.SYSTEM).verdict == Verdict.VERIFIED
    assert v.step(act_pkg, ok(manager="pip", package="pytest", dry_run=True, verified=True), ActionClass.SYSTEM).verdict == Verdict.VERIFIED
    assert v.step(act_pkg, ok(manager="pip", package="pytest", exit_code=1, timed_out=False, verified=False, error="not found"), ActionClass.SYSTEM).verdict == Verdict.FAILED
    assert v.step(act_pkg, ok(manager="pip", package="pytest", exit_code=0, timed_out=True, verified=False), ActionClass.SYSTEM).verdict == Verdict.FAILED
    assert v.step(act_pkg, ok(manager="pip", package="pytest", exit_code=0, timed_out=False, verified=False), ActionClass.SYSTEM).verdict == Verdict.UNCERTAIN
    assert v.step(act_pkg, ok(manager="pip", package="pytest"), ActionClass.SYSTEM).verdict == Verdict.UNCERTAIN
    assert v.step(act_pkg, ToolOutcome(False, "fail", {}, "invalid_package"), ActionClass.SYSTEM).verdict == Verdict.FAILED


def test_overlay_tools_verification(v):
    for adapter in ("overlay", "windows"):
        for tool in (
            "overlay_circle",
            "overlay_arrow",
            "overlay_pointer",
            "overlay_checklist",
            "overlay_text",
            "overlay_style",
            "overlay_clear",
        ):
            res = v.step(AgentAction(adapter, tool, {}), ok(kind="circle"), ActionClass.READ)
            assert res.verdict == Verdict.VERIFIED, (adapter, tool, res)
    assert v.step(
        AgentAction("overlay", "overlay_circle", {}),
        ToolOutcome(False, "disabled", {}, "overlay_disabled"),
        ActionClass.READ,
    ).verdict == Verdict.FAILED
    assert v.step(
        AgentAction("overlay", "overlay_text", {}),
        ok(verified=False, evidence="bad payload"),
        ActionClass.READ,
    ).verdict == Verdict.FAILED

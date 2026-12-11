from __future__ import annotations

import json

import pytest

from nikki.agent import policy_file
from nikki.agent.policy import PolicyContext, classify, looks_like_card_number, takeover_reason
from nikki.agent.policy_file import AgentPolicy
from nikki.agent.schemas import ActionClass, AgentAction
from nikki.core.mcp.security.risk_engine import RiskEngine

SHOP = "https://shop.example.test"
CTX = PolicyContext(page_url=f"{SHOP}/checkout.html", trusted_origins=frozenset({SHOP}))
DEFAULT = AgentPolicy()
STRICT = AgentPolicy(fill_needs_approval=True, click_needs_approval=True)
LOOSE_DL = AgentPolicy(download="auto")


def el(**kw):
    base = {
        "tag": "button", "type": "button", "name": "More", "role": "button", "secret": False, "submit": False,
        "secret_form": False, "form_action": "", "href": "", "visible": True, "disabled": False,
        "editable": False, "search_form": False, "origin": SHOP, "url": f"{SHOP}/checkout.html",
    }
    base.update(kw)
    return base


TEXT = el(tag="input", type="text", name="Full name", role="textbox", editable=True, form_action=f"{SHOP}/order.html")
PASSWORD = el(tag="input", type="password", name="Password", role="textbox", editable=True, secret=True, secret_form=True)
CARD = el(tag="input", type="text", name="Card number", role="textbox", editable=True, secret=True, secret_form=True)
OTP = el(tag="input", type="text", name="One-time code", role="textbox", editable=True, secret=True)
PLACE_ORDER = el(name="Place order", type="submit", submit=True, secret_form=True, form_action=f"{SHOP}/order.html")
PLAIN_LINK = el(tag="a", role="link", name="About us", href=f"{SHOP}/about.html")
SEARCH_BOX = el(tag="input", type="search", name="Search jobs", role="searchbox", editable=True, search_form=True,
                form_action=f"{SHOP}/search")
SEARCH_BTN = el(name="Search", type="submit", submit=True, search_form=True, form_action=f"{SHOP}/search")
DOWNLOAD_LINK = el(tag="a", role="link", name="Get the report", href=f"{SHOP}/download.txt")
FILE_INPUT = el(tag="input", type="file", name="Resume", role="file")


def browser(tool, **args):
    return AgentAction("browser", tool, args)


def decide(action, element=None, policy=DEFAULT, ctx=CTX):
    return classify(action, element, ctx, policy)


def is_auto(d):
    return d.allowed and not d.needs_approval


def is_ask(d):
    return d.allowed and d.needs_approval


def is_never(d):
    return not d.allowed and d.action_class == ActionClass.FORBIDDEN


@pytest.mark.parametrize("tool", ["browser_snapshot", "browser_read", "browser_status", "browser_inspect", "browser_screenshot"])
def test_row_read_tools_are_auto_and_not_tightenable(tool):
    d = decide(browser(tool), policy=STRICT)
    assert is_auto(d) and d.action_class == ActionClass.READ


def test_row_search_is_auto():
    assert is_auto(decide(browser("browser_search", query="event platforms pricing"), policy=STRICT))


def test_row_public_navigation_is_auto_unless_domain_blocked():
    assert is_auto(decide(browser("browser_open", url="example.com/pricing")))
    assert is_auto(decide(browser("browser_tabs", action="new", url="https://example.org")))
    blocked = AgentPolicy(blocked_domains=frozenset({"example.com"}))
    d = decide(browser("browser_open", url="https://www.example.com/x"), policy=blocked)
    assert is_never(d) and d.category == "blocked_domain"
    assert is_auto(decide(browser("browser_open", url="https://notexample.com"), policy=blocked))


@pytest.mark.parametrize("url", [
    "file:///C:/Windows/win.ini", "javascript:alert(1)", "data:text/html,hi", "chrome://settings", "edge://flags",
    "http://localhost:8080", "http://127.0.0.1/admin", "http://192.168.1.1", "http://10.0.0.5", "http://[::1]/",
    "http://printer.local", "http://169.254.169.254/latest/meta-data",
])
def test_row_local_and_non_web_navigation_is_forbidden(url):
    for pol in (DEFAULT, LOOSE_DL):
        assert is_never(decide(browser("browser_open", url=url), policy=pol))


def test_row_link_to_local_address_is_forbidden():
    d = decide(browser("browser_click", ref="e1"), el(tag="a", role="link", name="Router", href="http://192.168.0.1/"))
    assert is_never(d)
    d = decide(browser("browser_click", ref="e1"), el(tag="a", role="link", name="Open", href="file:///C:/x.txt"))
    assert is_never(d)


def test_row_ordinary_fill_is_auto_and_tightenable():
    assert is_auto(decide(browser("browser_fill", ref="e1", text="Prem"), TEXT))
    d = decide(browser("browser_fill", ref="e1", text="Prem"), TEXT, policy=STRICT)
    assert is_ask(d) and d.category == "fill_policy"
    assert is_auto(decide(browser("browser_select", ref="e2", option="India"), el(tag="select", role="combobox")))
    assert is_ask(decide(browser("browser_select", ref="e2", option="India"), el(tag="select"), policy=STRICT))


@pytest.mark.parametrize("field", [PASSWORD, CARD, OTP])
def test_row_secret_fields_are_forbidden_under_any_policy(field):
    for pol in (DEFAULT, STRICT, LOOSE_DL):
        d = decide(browser("browser_fill", ref="e1", text="hunter2"), field, policy=pol)
        assert is_never(d) and d.category == "secret_field"


def test_card_number_typed_into_an_ordinary_field_is_forbidden():
    d = decide(browser("browser_fill", ref="e1", text="4111 1111 1111 1111"), TEXT)
    assert is_never(d) and d.category == "secret_value"
    assert looks_like_card_number("4111-1111-1111-1111")
    assert not looks_like_card_number("Order 1234567890123")
    assert not looks_like_card_number("+91 98765 43210")


def test_row_plain_click_is_auto_and_tightenable():
    assert is_auto(decide(browser("browser_click", ref="e1"), PLAIN_LINK))
    d = decide(browser("browser_click", ref="e1"), PLAIN_LINK, policy=STRICT)
    assert is_ask(d) and d.category == "click_policy"


@pytest.mark.parametrize("element", [
    PLACE_ORDER,
    el(name="Delete account"),
    el(name="Send message"),
    el(name="Pay now"),
    el(name="Continue", secret_form=True),
    el(tag="input", type="submit", name="Go", submit=True, form_action=f"{SHOP}/x"),
])
def test_row_danger_click_needs_approval_under_any_policy(element):
    for pol in (DEFAULT, STRICT, LOOSE_DL):
        d = decide(browser("browser_click", ref="e1"), element, policy=pol)
        assert is_ask(d) and d.action_class == ActionClass.CONSEQUENTIAL


def test_search_submit_is_not_treated_as_a_purchase():
    assert is_auto(decide(browser("browser_click", ref="e1"), SEARCH_BTN))
    assert is_auto(decide(browser("browser_press", key="Enter", ref="e1"), SEARCH_BOX))


def test_row_enter_in_a_form_needs_approval():
    d = decide(browser("browser_press", key="Enter", ref="e1"), TEXT)
    assert is_ask(d) and d.category == "enter_in_form"
    d = decide(browser("browser_press", key="Enter"))
    assert is_ask(d) and d.category == "enter_unknown_focus"
    d = decide(browser("browser_press", key="Space", ref="e1"), PLACE_ORDER)
    assert is_ask(d)
    assert is_auto(decide(browser("browser_press", key="Tab")))
    assert is_auto(decide(browser("browser_press", key="PageDown")))


def test_row_download_needs_approval_by_default_and_user_may_loosen():
    d = decide(browser("browser_download", ref="e1"), DOWNLOAD_LINK)
    assert is_ask(d) and d.category == "download"
    assert is_auto(decide(browser("browser_download", ref="e1"), DOWNLOAD_LINK, policy=LOOSE_DL))


@pytest.mark.parametrize("action,element", [
    (browser("browser_upload", ref="e1", path=r"C:\Users\x\Documents\cv.pdf"), FILE_INPUT),
    (browser("browser_click", ref="e1"), FILE_INPUT),
    (browser("browser_click", ref="e1"), el(name="Send")),
    (browser("browser_click", ref="e1"), el(name="Buy now")),
    (browser("browser_click", ref="e1"), el(name="Remove item")),
    (browser("browser_click", ref="e1"), el(name="Save", url="https://mail.example.test/settings/security")),
])
def test_row_upload_send_pay_delete_settings_need_approval(action, element):
    for pol in (DEFAULT, LOOSE_DL):
        d = decide(action, element, policy=pol)
        assert is_ask(d) and d.action_class == ActionClass.CONSEQUENTIAL


def test_row_cross_origin_consequential_needs_approval():
    other = el(tag="a", role="link", name="Get the report", href="https://files.other.test/r.txt",
               origin="https://files.other.test", url="https://files.other.test/page")
    d = decide(browser("browser_download", ref="e1"), other, policy=LOOSE_DL)
    assert is_ask(d) and d.category == "cross_origin"
    assert is_auto(decide(browser("browser_download", ref="e1"), DOWNLOAD_LINK, policy=LOOSE_DL))


def test_row_captcha_and_login_walls_pause():
    assert takeover_reason({"title": "Just a moment", "headings": ["Verify you are human"], "refs": []}) == "captcha"
    assert takeover_reason({"title": "x", "refs": [{"name": "I'm not a robot", "type": "checkbox"}]}) == "captcha"
    assert takeover_reason({"title": "Sign in", "refs": [{"name": "Password", "type": "password", "secret": True}]}) == "login"
    assert takeover_reason({"title": "Checkout", "refs": [{"name": "Card number", "type": "text", "secret": True}]}) == ""


def test_element_tools_without_a_fresh_fingerprint_are_refused():
    for tool in ("browser_click", "browser_fill", "browser_select", "browser_download", "browser_upload"):
        d = decide(browser(tool, ref="e1", text="x"), None)
        assert is_never(d) and d.category == "element_unknown"


def test_unknown_tools_and_adapters_are_forbidden():
    assert is_never(decide(browser("browser_evaluate", script="1")))
    assert is_never(decide(AgentAction("shell", "run", {})))


def test_windows_actions_follow_the_risk_engine():
    assert is_auto(decide(AgentAction("windows", "search_files", {"query": "x"})))
    d = decide(AgentAction("windows", "kill_process", {"pid": 42}))
    assert is_ask(d) and d.action_class == ActionClass.DESTRUCTIVE
    assert is_ask(decide(AgentAction("windows", "never_heard_of_it", {})))


def test_risk_engine_entry_point_delegates():
    d = RiskEngine.classify_agent_action(browser("browser_fill", ref="e1", text="x"), PASSWORD, CTX, DEFAULT)
    assert is_never(d)


def test_policy_file_is_tighten_only(tmp_path):
    path = tmp_path / "automation_policy.json"
    path.write_text(json.dumps({
        "fill_needs_approval": True,
        "click_needs_approval": "yes",
        "download": "auto",
        "blocked_domains": ["https://www.Facebook.com/login", "*.tiktok.com", "not a domain", 5],
        "allow_secret_fill": True,
        "allow_local": True,
        "danger_click": "auto",
    }), encoding="utf-8")
    pol = policy_file.load(path)
    assert pol.fill_needs_approval is True
    assert pol.click_needs_approval is False
    assert pol.download == "auto"
    assert pol.blocked_domains == frozenset({"facebook.com", "tiktok.com"})
    assert set(pol.ignored) == {"allow_local", "allow_secret_fill", "click_needs_approval", "danger_click"}
    assert is_never(decide(browser("browser_fill", ref="e1", text="x"), PASSWORD, policy=pol))
    assert is_ask(decide(browser("browser_click", ref="e1"), PLACE_ORDER, policy=pol))
    assert is_never(decide(browser("browser_open", url="http://127.0.0.1"), policy=pol))
    assert is_never(decide(browser("browser_open", url="https://m.facebook.com"), policy=pol))


def test_policy_file_missing_or_broken_means_defaults(tmp_path):
    assert policy_file.load(tmp_path / "nope.json") == policy_file.DEFAULT
    broken = tmp_path / "broken.json"
    broken.write_text("{not json", encoding="utf-8")
    assert policy_file.load(broken) == policy_file.DEFAULT
    listy = tmp_path / "list.json"
    listy.write_text("[]", encoding="utf-8")
    assert policy_file.load(listy) == policy_file.DEFAULT


def test_policy_file_round_trips(tmp_path):
    pol = AgentPolicy(click_needs_approval=True, download="auto", blocked_domains=frozenset({"example.com"}))
    path = policy_file.save(pol, tmp_path / "p.json")
    assert policy_file.load(path) == pol


@pytest.mark.parametrize("title, wall", [
    ("Attention Required! | Cloudflare", True),
    ("Just a moment...", True),
    ("Client Challenge", True),
    ("Access Denied", True),
    ("How to fix access denied errors in Windows", False),
    ("Verify you are human", True),
    ("Just a moment of calm: a guide to breathing", False),
    ("Browsers | Playwright Python", False),
])
def test_human_check_titles(title, wall):
    from nikki.agent.policy import is_human_check

    assert is_human_check(title) is wall


def test_new_browser_and_windows_tools_policy():
    assert is_auto(decide(browser("browser_scroll", direction="down", amount=300)))
    assert is_auto(decide(browser("browser_hover", ref="e1")))
    assert is_auto(decide(browser("browser_wait", text="Loaded")))

    assert is_auto(decide(AgentAction("windows", "list_windows", {})))
    assert is_auto(decide(AgentAction("windows", "app_inspect", {"window": "Notepad"})))
    assert is_auto(decide(AgentAction("windows", "window_manage", {"app": "Notepad", "action": "focus"})))
    assert is_never(decide(AgentAction("windows", "window_manage", {"app": "Notepad", "action": "nuke"})))

    hotkey = decide(AgentAction("windows", "app_hotkey", {"window": "Notepad", "keys": "ctrl+s"}))
    assert is_ask(hotkey) and hotkey.action_class == ActionClass.CONSEQUENTIAL

    keys = decide(AgentAction("windows", "app_send_keys", {"window": "Notepad", "text": "hello"}))
    assert is_ask(keys) and keys.action_class == ActionClass.INPUT

    card = decide(AgentAction("windows", "app_send_keys", {"window": "Notepad", "text": "4111 1111 1111 1111"}))
    assert is_never(card) and card.category == "secret_value"

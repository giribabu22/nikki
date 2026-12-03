from __future__ import annotations

import pytest

from agent_harness import BASE, Harness
from nikki.agent.browser_session import AgentError, safe_filename


@pytest.fixture(scope="module")
def h(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("agent_act")
    harness = Harness(tmp)
    harness.uploads = tmp / "uploads"
    harness.uploads.mkdir()
    harness.browser.upload_roots = [harness.uploads]
    yield harness
    harness.close()


def _ref(h, name, url=None):
    if url:
        h.run(h.browser.open(url))
    snap = h.run(h.browser.snapshot())
    return next(r["ref"] for r in snap["refs"] if r["name"] == name)


def test_fill_verifies_and_never_echoes(h):
    ref = _ref(h, "Full name", f"{BASE}/checkout.html")
    data = h.run(h.browser.fill(ref, "Asha Rao"))
    assert data["verified"] and data["field"] == "Full name"
    assert "Asha Rao" not in str(data)


@pytest.mark.parametrize("field", ["Card number", "CVV"])
def test_fill_refuses_card_fields(h, field):
    ref = _ref(h, field, f"{BASE}/checkout.html")
    with pytest.raises(AgentError) as err:
        h.run(h.browser.fill(ref, "4111111111111111"))
    assert err.value.code == "secret_field"


def test_fill_refuses_password(h):
    ref = _ref(h, "Password", f"{BASE}/login.html")
    with pytest.raises(AgentError) as err:
        h.run(h.browser.fill(ref, "hunter2"))
    assert err.value.code == "secret_field"


def test_fill_refuses_non_text(h):
    ref = _ref(h, "Place order", f"{BASE}/checkout.html")
    with pytest.raises(AgentError) as err:
        h.run(h.browser.fill(ref, "x"))
    assert err.value.code == "not_text_field"


def test_select_option(h):
    ref = _ref(h, "Country", f"{BASE}/checkout.html")
    data = h.run(h.browser.select(ref, "Germany"))
    assert data["selected"] == "Germany" and data["verified"]
    with pytest.raises(AgentError):
        h.run(h.browser.select(ref, "Atlantis"))


def test_click_without_effect_reports_no_change(h):
    ref = _ref(h, "Apply coupon", f"{BASE}/checkout.html")
    data = h.run(h.browser.click(ref))
    assert data["changed"] is False


def test_click_submit_navigates_and_refs_go_stale(h):
    ref = _ref(h, "Place order", f"{BASE}/checkout.html")
    data = h.run(h.browser.click(ref))
    assert data["url_changed"] and data["title"] == "Order confirmed"
    with pytest.raises(AgentError) as err:
        h.run(h.browser.click(ref))
    assert err.value.code == "stale_ref"


def test_press_enter_in_field_submits(h):
    ref = _ref(h, "Full name", f"{BASE}/checkout.html")
    data = h.run(h.browser.press("Enter", ref))
    assert data["url_changed"] and "order.html" in data["url"]
    with pytest.raises(AgentError):
        h.run(h.browser.press("Control+W"))


def test_fingerprint_marks_search_fields(h):
    ref = _ref(h, "Search jobs", f"{BASE}/upload.html")
    assert h.run(h.browser.inspect(ref))["search_form"] is True
    name_ref = _ref(h, "Full name", f"{BASE}/checkout.html")
    assert h.run(h.browser.inspect(name_ref))["search_form"] is False


def test_download_lands_in_downloads_dir(h):
    ref = _ref(h, "Price list", f"{BASE}/index.html")
    data = h.run(h.browser.download(ref))
    assert data["file"] == "download.txt" and data["size"] > 0
    assert str(h.browser.downloads) in data["path"]


def test_executable_download_is_refused(h):
    ref = _ref(h, "Get the helper app", f"{BASE}/upload.html")
    with pytest.raises(AgentError) as err:
        h.run(h.browser.download(ref))
    assert err.value.code == "blocked_file_type"
    assert not list(h.browser.downloads.glob("setup*.exe"))


def test_upload_allowed_and_refused(h, tmp_path):
    ok_file = h.uploads / "resume.pdf"
    ok_file.write_bytes(b"%PDF-1.4 resume")
    ref = _ref(h, "Resume", f"{BASE}/upload.html")
    assert h.run(h.browser.upload(ref, str(ok_file)))["file"] == "resume.pdf"

    outside = tmp_path / "elsewhere.pdf"
    outside.write_bytes(b"x")
    with pytest.raises(AgentError) as err:
        h.run(h.browser.upload(ref, str(outside)))
    assert err.value.code == "upload_outside_roots"

    secret = h.uploads / ".env"
    secret.write_text("KEY=1")
    with pytest.raises(AgentError) as err:
        h.run(h.browser.upload(ref, str(secret)))
    assert err.value.code == "secret_file"

    with pytest.raises(AgentError) as err:
        h.run(h.browser.upload(ref, str(h.uploads / "missing.pdf")))
    assert err.value.code == "no_file"


def test_safe_filename():
    assert safe_filename("../../evil.txt") == "evil.txt"
    assert safe_filename('a<b>:c?.pdf') == "a_b__c_.pdf"
    assert safe_filename("CON.txt").startswith("download_")

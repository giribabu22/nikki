from __future__ import annotations

import urllib.parse
from types import SimpleNamespace

import pytest

from nikki.agent import gateway, tool_registry
from nikki.ai import threads
from nikki.ai.conversation import ConversationContext
from nikki.ai.semantic_memory import SemanticMemoryStore
from nikki.ai.threads import ThreadStore
from nikki.automation import commands
from nikki.automation.command_intents import register_all_intents
from nikki.companion import info, weather_watch
from nikki.core import permissions
from nikki.core.intents import REGISTRY
from nikki.interaction import tts

register_all_intents(commands)

NETWORK_INTENTS = {"CURRENCY", "DEFINE", "MY_IP", "NEWS_TODAY", "TRANSLATE", "WEATHER_CURRENT",
                   "WEATHER_LOCATION", "WHO_IS"}
LOCAL_FIRST_INTENTS = {"TIME_IN", "TIME_AT_HOME", "GOLD_PRICE", "GOLD_DASHBOARD"}
NETWORK_TOOLS = {"get_weather"}
LOOKUP_HOSTS = {"wttr.in", "feeds.bbci.co.uk", "news.google.com", "open.er-api.com", "en.wikipedia.org",
                "api.dictionaryapi.dev", "api.ipify.org", "worldtimeapi.org", "www.google.com",
                "translate.google.com", "www.goodreturns.in"}
PHRASES = [
    ("weather in London", "WEATHER_LOCATION"),
    ("what's the weather today", "WEATHER_CURRENT"),
    ("news today", "NEWS_TODAY"),
    ("currency USD to INR", "CURRENCY"),
    ("who is Ada Lovelace", "WHO_IS"),
    ("define serendipity", "DEFINE"),
    ("translate hola amigo", "TRANSLATE"),
    ("what is my ip", "MY_IP"),
]


class _Reply:
    status_code = 200

    def __init__(self, url):
        host = urllib.parse.urlsplit(url).hostname
        if host == "open.er-api.com":
            self.text = ""
            self._json = {"rates": {"INR": 83.4, "EUR": 0.9, "USD": 1.0}}
        elif host in ("feeds.bbci.co.uk", "news.google.com"):
            self.text = "<rss><channel><item><title>One</title></item><item><title>Two</title></item></channel></rss>"
            self._json = None
        elif host == "en.wikipedia.org":
            self.text = ""
            self._json = {"type": "standard", "extract": "Ada Lovelace was a mathematician. She wrote programs."}
        elif host == "api.dictionaryapi.dev":
            self.text = ""
            self._json = [{"meanings": [{"partOfSpeech": "noun", "definitions": [{"definition": "luck"}]}]}]
        elif host == "api.ipify.org":
            self.text = ""
            self._json = {"ip": "203.0.113.7"}
        elif host == "worldtimeapi.org":
            self.text = ""
            self._json = {"datetime": "2026-12-17T10:30:00+00:00"}
        elif host == "www.goodreturns.in":
            self.text = "<tr><td>1 gram</td><td>9,100</td><td>8,400</td></tr>"
            self._json = None
        else:
            self.text = "London: +15C"
            self._json = None

    def raise_for_status(self):
        pass

    def json(self):
        if self._json is None:
            raise ValueError("not json")
        return self._json


@pytest.fixture
def grants(monkeypatch):
    current = dict(permissions.DEFAULT_PERMISSIONS)
    monkeypatch.setattr(permissions, "_cache", current)
    monkeypatch.setattr(permissions, "_cache_path", permissions.PERMISSIONS_FILE)
    monkeypatch.setattr(permissions, "_cache_sig", permissions._file_sig(permissions.PERMISSIONS_FILE))
    return current


@pytest.fixture
def net(monkeypatch):
    calls: list[str] = []

    def fake_get(url, *a, **k):
        calls.append(url)
        return _Reply(url)

    monkeypatch.setattr(info.requests, "get", fake_get)
    monkeypatch.setattr(info, "_weather_cache", {})

    class FakeTranslator:
        def __init__(self, source="auto", target="en"):
            self.target = target

        def translate(self, word):
            calls.append(f"https://translate.google.com/?q={word}")
            return "hello friend"

    monkeypatch.setattr(info, "GoogleTranslator", FakeTranslator)
    return calls


@pytest.fixture
def said(monkeypatch):
    lines: list[str] = []
    monkeypatch.setattr(tts, "say", lambda text, *a, **k: lines.append(str(text)))
    monkeypatch.setattr(tts, "perform", lambda text, *a, **k: lines.append(str(text)))
    return lines


@pytest.fixture
def state(monkeypatch, tmp_path):
    import nikki.core.config as cfg

    monkeypatch.setattr(commands.history, "record", lambda *_a, **_k: None)
    monkeypatch.setattr(cfg, "HOME_LOCATION", "")
    return SimpleNamespace(
        muted=False,
        bus=None,
        level_meter=None,
        conversation=ConversationContext(),
        threads=ThreadStore(),
        semantic_memory=SemanticMemoryStore(path=tmp_path / "facts.json"),
        needs=SimpleNamespace(apply_event=lambda *_a: None),
        session=SimpleNamespace(reset=lambda: None),
        reminders=SimpleNamespace(add=lambda *_a: None),
        affection=SimpleNamespace(record=lambda *_a, **_k: None),
    )


def _refused(lines):
    title = permissions.PERMISSION_METADATA["network_lookup"]["title"]
    return any(title in line and "Nikki Hub" in line for line in lines)


def test_network_lookup_is_a_hub_permission_that_starts_off():
    assert permissions.DEFAULT_PERMISSIONS["network_lookup"] is False
    meta = permissions.PERMISSION_METADATA["network_lookup"]
    assert meta["title"] and meta["description"] and meta["category"]
    assert "network_lookup" in tool_registry.PERMISSIONS
    assert "network_lookup" not in permissions.ESSENTIAL_PERMISSIONS


@pytest.mark.parametrize("raw", ['{"permissions":{"network_lookup":"false"}}',
                                 '{"permissions":{"network_lookup":1}}', '{"permissions":[]}', '{'])
def test_damaged_grants_cannot_enable_lookups(raw, tmp_path, monkeypatch):
    path = tmp_path / "permissions.json"
    path.write_text(raw, encoding="utf-8")
    monkeypatch.setattr(permissions, "PERMISSIONS_FILE", path)
    monkeypatch.setattr(permissions, "_cache", None)
    assert not info.lookup_allowed()
    assert gateway.tool_denial("get_weather").permission == "network_lookup"


@pytest.mark.parametrize("raw", ['{"permissions":[]}', '{'])
def test_a_damaged_store_turns_every_switch_off(raw, tmp_path, monkeypatch):
    path = tmp_path / "permissions.json"
    path.write_text(raw, encoding="utf-8")
    monkeypatch.setattr(permissions, "PERMISSIONS_FILE", path)
    monkeypatch.setattr(permissions, "_cache", None)
    assert any(permissions.DEFAULT_PERMISSIONS.values())
    assert not any(permissions.get_all_permissions().values())


def test_disabled_lookups_stop_before_dns_search_and_feed_requests(grants, net, monkeypatch):
    from nikki.agent import search
    from nikki.agent.skills import research, site_search
    from nikki.companion import calendar_ics
    from nikki.core import deps_check
    from nikki.core.mcp.servers import browser_mcp_server

    def unexpected(*args, **kwargs):
        pytest.fail("unexpected network or browser access")

    monkeypatch.setattr(permissions, "validate_public_http_url", unexpected)
    assert not calendar_ics.read_ics_text("webcal://example.com/remote.ics")
    assert "Blocked" in browser_mcp_server.fetch_webpage_summary("https://example.com/")
    assert deps_check.check_sources(head=unexpected)[0].status == deps_check.SKIP
    assert not site_search.run("amazon", "book", open_url=unexpected)[0]
    assert not research.run(None, "read", urls=["https://example.com"]).success
    with pytest.raises(search.SearchError) as exc:
        search.api_search("query", search.SearchConfig("brave"), key="fake", get=unexpected)
    assert exc.value.code == "permission_denied" and not net


@pytest.mark.parametrize("name", ["WEB_SEARCH", "BOOK_SEARCH", "YOUTUBE_SEARCH", "browser_search",
                                  "web_search", "fetch_webpage_summary", "PLAY_MUSIC", "play_music"])
def test_search_needs_both_browser_and_network_access(name):
    spec = tool_registry.spec_for(name)
    assert spec.permission in {"browser_tabs", "browser_agent"}
    assert gateway.authorize(spec, {spec.permission: True}).permission == "network_lookup"
    assert gateway.authorize(spec, {"network_lookup": True}).permission == spec.permission
    assert gateway.authorize(spec, {"network_lookup": True, spec.permission: True}) is None


class _NoBrowser:
    def __getattr__(self, name):
        pytest.fail(f"browser used: {name}")


@pytest.fixture
def no_media(monkeypatch):
    import webbrowser

    from nikki.automation import web_actions, web_goal

    def opened(url, *a, **k):
        pytest.fail("opened " + url)

    monkeypatch.setattr(web_actions, "_music_page", None)
    monkeypatch.setattr(web_goal, "open_url", opened)
    monkeypatch.setattr(webbrowser, "open", opened)
    done = []
    monkeypatch.setattr(commands, "_action_done", lambda *a, **k: done.append(a))
    return done


@pytest.mark.parametrize("site", ["youtube", "youtube music", "yt music", "spotify", "netflix"])
def test_a_refused_play_never_reports_success(grants, said, no_media, site):
    from nikki.agent.skills import play_media

    ok, speech, spoke = play_media.run(site, "lofi beats", browser=_NoBrowser())
    assert ok is False
    assert _refused([speech] + said)
    assert spoke is False or _refused(said)


@pytest.mark.parametrize("site", ["youtube", "youtube music"])
def test_a_play_refused_inside_the_browser_step_is_not_a_success(grants, said, no_media, monkeypatch, site):
    from nikki.agent.skills import play_media
    from nikki.automation import web_actions

    def revoked():
        grants["network_lookup"] = False
        return False

    grants["network_lookup"] = True
    monkeypatch.setattr(web_actions, "_search_allowed", revoked)
    ok, speech, spoke = play_media.run(site, "lofi beats", browser=_NoBrowser())
    assert ok is False and spoke is True and _refused([speech])


@pytest.fixture
def no_browser_helpers(monkeypatch):
    from nikki.automation import web_actions

    def reached(*a, **k):
        pytest.fail("browser helper reached")

    monkeypatch.setattr(web_actions, "play_song", reached)
    monkeypatch.setattr(web_actions, "open_youtube_search", reached)


@pytest.mark.parametrize("site", ["youtube", "youtube music"])
def test_a_refused_play_stops_before_the_browser_helpers(grants, said, no_media, no_browser_helpers, site):
    from nikki.agent.skills import play_media

    ok, speech, spoke = play_media.run(site, "lofi beats", browser=_NoBrowser())
    assert (ok, spoke) == (False, False) and _refused([speech])


def test_the_music_handler_refuses_before_the_browser_helper(grants, said, state, no_media, no_browser_helpers):
    intent = next(i for i in REGISTRY._intents.values() if i.name == "PLAY_MUSIC")
    result = intent.handler(state, "play some music", browser=_NoBrowser())
    assert result.ok is False and _refused([result.speech])


def test_music_revoked_during_the_browser_step_is_not_a_success(grants, said, state, no_media, monkeypatch):
    from nikki.automation import web_actions

    def revoked(browser, text):
        grants["network_lookup"] = False
        return False

    grants["network_lookup"] = True
    monkeypatch.setattr(web_actions, "play_song", revoked)
    intent = next(i for i in REGISTRY._intents.values() if i.name == "PLAY_MUSIC")
    result = intent.handler(state, "play some music", browser=_NoBrowser())
    assert result.ok is False
    assert result.data == {"error": "permission_denied", "permission": "network_lookup"}
    assert no_media == []


def test_youtube_music_refuses_before_touching_the_browser(grants, said, no_media):
    from nikki.automation import web_actions

    assert web_actions.play_song(_NoBrowser(), "play lofi beats") is False
    assert web_actions.last_play_result() is False
    assert _refused(said)


@pytest.mark.parametrize("text,name", [
    ("play lofi beats on youtube music", "WEB_GOAL"),
    ("play some music", "PLAY_MUSIC"),
    ("play lofi beats on youtube", "YOUTUBE_SEARCH"),
    ("play lofi beats on spotify", "WEB_GOAL"),
])
def test_music_and_media_searches_need_the_switch(grants, said, state, no_media, text, name):
    grants.update(browser_tabs=True, browser_agent=True)
    assert REGISTRY.match(text)[0].name == name
    commands.handle(text, _NoBrowser(), state, source="voice")
    assert _refused(said)
    assert no_media == []


@pytest.mark.parametrize("name,text", [("PLAY_MUSIC", "play some music"),
                                       ("YOUTUBE_SEARCH", "play lofi beats on youtube")])
def test_music_handlers_report_a_refusal_as_a_failure(grants, said, state, no_media, name, text):
    intent = next(i for i in REGISTRY._intents.values() if i.name == name)
    result = intent.handler(state, text, browser=_NoBrowser())
    assert result.ok is False
    assert result.data == {"error": "permission_denied", "permission": "network_lookup"}
    assert _refused([result.speech] + said)
    assert no_media == []


def test_music_plays_once_the_switch_is_on(grants, said, state, no_media, monkeypatch):
    from nikki.automation import web_actions

    played = []
    monkeypatch.setattr(web_actions, "play_song", lambda browser, text: played.append(text) or True)
    grants["network_lookup"] = True
    commands.handle("play some music", None, state, source="voice")
    assert played and not _refused(said)


def test_update_checks_keep_their_own_control(grants, said, state, monkeypatch, tmp_path):
    from nikki.core import updater

    calls = []
    feed = {"version": "99.0.0", "url": "https://example.com/NikkiSetup.exe"}
    monkeypatch.setattr(updater, "UPDATER_STATE_FILE", tmp_path / "updater.json")
    monkeypatch.setattr(updater.requests, "get", lambda url, timeout=5.0: calls.append(url) or SimpleNamespace(
        raise_for_status=lambda: None, json=lambda: feed))
    assert grants["network_lookup"] is False
    monkeypatch.setattr(updater, "UPDATE_URL", "")
    assert updater.check_for_update() is None and calls == []
    commands.handle("check for updates", None, state, source="voice")
    assert calls == [] and "no automatic update feed" in said[-1]
    monkeypatch.setattr(updater, "UPDATE_URL", "https://example.com/update.json")
    commands.handle("check for updates", None, state, source="voice")
    assert calls == ["https://example.com/update.json"]
    assert "99.0.0" in said[-1] and not _refused(said)


@pytest.mark.parametrize("call", [info.news_today, lambda: info.time_in("Narnia")])
def test_revocation_stops_fallback_requests(grants, said, monkeypatch, call):
    calls = []

    def fail(url, **kwargs):
        calls.append(url)
        grants["network_lookup"] = False
        raise info.requests.ConnectionError()

    monkeypatch.setattr(info.requests, "get", fail)
    grants["network_lookup"] = True
    assert call() is None and len(calls) == 1 and _refused(said)


def test_weather_requires_a_nonempty_city(grants, net, said):
    grants["network_lookup"] = True
    assert info.weather("   ") is None and "city" in said[-1]
    assert info.weather_line("") is None and weather_watch._fetch_condition("") is None
    assert net == []


def test_refused_weather_is_not_replanned(grants, state, net, said, monkeypatch):
    monkeypatch.setattr(commands.request_router, "enabled", lambda: True)
    monkeypatch.setattr(commands.request_router, "route_outcome", lambda *a, **k: pytest.fail("replanned"))
    commands.handle("weather in Paris", None, state, source="voice")
    assert _refused(said) and not net


def test_a_fresh_install_has_no_network_lookup(tmp_path, monkeypatch):
    monkeypatch.setattr(permissions, "PERMISSIONS_FILE", tmp_path / "permissions.json")
    monkeypatch.setattr(permissions, "_cache", None)
    assert permissions.is_granted("network_lookup") is False


def test_a_saved_file_from_before_the_switch_existed_keeps_it_off(tmp_path, monkeypatch):
    path = tmp_path / "permissions.json"
    old = {k: True for k in permissions.DEFAULT_PERMISSIONS if k != "network_lookup"}
    permissions.save_json_atomic(path, {"permissions": old, "prompted": True})
    monkeypatch.setattr(permissions, "PERMISSIONS_FILE", path)
    monkeypatch.setattr(permissions, "_cache", None)
    assert permissions.is_granted("network_lookup") is False


def test_only_external_lookups_use_network_lookup():
    intents = {i.name for i in REGISTRY._intents.values()
               if tool_registry.intent_permission(i.name) == "network_lookup"}
    tools = {n for n, s in tool_registry.all_specs().items() if s.permission == "network_lookup"}
    assert intents == NETWORK_INTENTS
    assert tools == NETWORK_TOOLS


@pytest.mark.parametrize("text,name", PHRASES)
def test_lookups_are_refused_until_granted(grants, net, said, state, text, name):
    assert REGISTRY.match(text)[0].name == name
    commands.handle(text, None, state, source="voice")
    assert net == []
    assert _refused(said)
    assert state.threads.active() is None


@pytest.mark.parametrize("text,name", PHRASES)
def test_granted_lookups_run_without_asking(grants, net, said, state, text, name):
    grants["network_lookup"] = True
    state.semantic_memory.remember("lives_in", "Pune")
    for _ in range(3):
        info._weather_cache.clear()
        commands.handle(text, None, state, source="voice")
        assert state.threads.active() is None
    assert len(net) >= 3
    assert {urllib.parse.urlsplit(u).hostname for u in net} <= LOOKUP_HOSTS
    assert not _refused(said)


def test_planner_weather_is_refused_then_runs_once_granted(grants, net, said):
    from nikki.ai.planner import AIPlanner
    from nikki.core.state import NikkiState

    st = NikkiState()
    st.threads = threads.ThreadStore()
    refused = AIPlanner(st).execute_tool("get_weather", {"city": "London"})
    assert refused.ok is False
    assert refused.data == {"error": "permission_denied", "permission": "network_lookup"}
    assert net == []
    grants["network_lookup"] = True
    assert AIPlanner(st).execute_tool("get_weather", {"city": "London"}).ok is True
    assert net and urllib.parse.urlsplit(net[0]).hostname == "wttr.in"


def test_the_planner_only_offers_weather_when_granted(grants):
    from nikki.ai import planner

    assert "get_weather" not in {t["function"]["name"] for t in planner.tool_definitions("")}
    grants["network_lookup"] = True
    assert "get_weather" in {t["function"]["name"] for t in planner.tool_definitions("")}


def test_background_lookups_stay_off_until_granted(grants, net, said):
    from nikki.companion import daily

    assert info.weather_line("London") is None
    assert weather_watch._fetch_condition("London") is None
    assert daily._weather_line() is None
    assert net == []
    assert said == []


@pytest.mark.parametrize("call", [
    lambda: info.weather("London"),
    lambda: info.news_today(),
    lambda: info.currency_rate("USD", "INR"),
    lambda: info.who_is("Ada Lovelace"),
    lambda: info.define("serendipity"),
    lambda: info.translate("hola"),
    lambda: info.my_ip(),
])
def test_direct_calls_refuse_and_say_which_switch(grants, net, said, call):
    assert call() is None
    assert net == []
    assert _refused(said)


def test_revoking_stops_the_next_lookup(grants, net, said, state, tmp_path, monkeypatch):
    monkeypatch.setattr(permissions, "PERMISSIONS_FILE", tmp_path / "permissions.json")
    permissions.set_permission("network_lookup", True)
    commands.handle("weather in London", None, state, source="voice")
    assert len(net) == 1
    permissions.set_permission("network_lookup", False)
    monkeypatch.setattr(permissions, "_cache", None)
    commands.handle("weather in London", None, state, source="voice")
    commands.handle("news today", None, state, source="voice")
    assert len(net) == 1
    assert _refused(said)


def test_revoking_drops_the_cached_reading_too(grants, net):
    grants["network_lookup"] = True
    assert info.weather_line("London") == "London: +15C"
    grants["network_lookup"] = False
    assert info.weather_line("London") is None
    assert len(net) == 1


def test_revoked_between_the_place_question_and_the_answer(grants, net, said, state):
    grants["network_lookup"] = True
    commands.handle("what's the weather today", None, state, source="voice")
    assert state.threads.active().kind == threads.WEATHER_PLACE
    grants["network_lookup"] = False
    commands.handle("Hyderabad", None, state, source="voice")
    assert net == []
    assert _refused(said)


def test_a_failing_permission_store_refuses(monkeypatch, net, said):
    def boom(_name):
        raise OSError("disk gone")

    monkeypatch.setattr(permissions, "is_granted", boom)
    assert info.lookup_allowed() is False
    assert info.weather("London") is None
    assert net == []


def test_network_lookup_grants_nothing_else():
    only = {"network_lookup": True}
    leaked = sorted(n for n, s in tool_registry.all_specs().items()
                    if s.permission not in ("none", "network_lookup") and gateway.authorize(s, only) is None)
    assert leaked == []
    leaked = sorted(i.name for i in REGISTRY._intents.values()
                    if tool_registry.intent_permission(i.name) not in ("none", "network_lookup")
                    and gateway.authorize(tool_registry.intent_spec(i), only) is None)
    assert leaked == []


@pytest.mark.parametrize("tool", ["browser_open", "browser_search", "browser_click", "browser_download",
                                  "mybrowser_navigate", "web_search", "navigate_browser", "organize_downloads",
                                  "kill_process", "flush_dns_cache", "run_terminal_command", "open_app"])
def test_named_browser_download_and_system_tools_stay_refused(tool):
    assert tool in tool_registry.all_specs()
    denial = gateway.authorize(tool_registry.spec_for(tool), {"network_lookup": True})
    assert denial is not None and denial.code == "permission_denied"


@pytest.mark.parametrize("name", ["OPEN_WEBSITE", "WEB_SEARCH", "BROWSE_OPEN", "WEB_GOAL", "DOWNLOAD_MODELS",
                                  "MCP_ORGANIZE_DOWNLOADS", "OPEN_APP", "SYSTEM_LOCK"])
def test_browser_download_and_system_intents_do_not_read_network_lookup(name):
    assert REGISTRY.get(name) is not None
    assert tool_registry.intent_permission(name) != "network_lookup"


def test_download_tools_never_use_network_lookup():
    downloads = {n: s.permission for n, s in tool_registry.all_specs().items() if "download" in n}
    assert "browser_download" in downloads
    assert "network_lookup" not in downloads.values()


def test_other_switches_do_not_grant_network_lookup():
    everything_else = {k: True for k in permissions.DEFAULT_PERMISSIONS if k != "network_lookup"}
    for name in NETWORK_INTENTS:
        denial = gateway.authorize(tool_registry.intent_spec(REGISTRY.get(name)), everything_else)
        assert denial is not None and denial.permission == "network_lookup"
    assert gateway.authorize(tool_registry.spec_for("get_weather"), everything_else) is not None


def test_network_lookup_does_not_start_web_tasks(grants):
    from nikki.agent import control

    grants.update({k: False for k in grants})
    grants["network_lookup"] = True
    ok, permission, _reason = control._check_permission("research flights to Goa", "research")
    assert ok is False and permission == "browser_agent"


def test_lookups_only_reach_their_fixed_hosts(grants, net, said):
    grants["network_lookup"] = True
    info.weather("evil.example.com/steal?x=1")
    info.weather("x@evil.example.com")
    info.news_today()
    info.currency_rate("USD", "INR")
    assert net
    assert {urllib.parse.urlsplit(u).hostname for u in net} <= LOOKUP_HOSTS


@pytest.mark.parametrize("code", ["evil.com", "US/", "../", "U$D", "ÄÖÜ"])
def test_a_malformed_currency_code_makes_no_request(grants, net, said, code):
    grants["network_lookup"] = True
    assert info.currency_rate(code, "INR") is None
    assert info.currency_rate("USD", code) is None
    assert net == []


def test_essentials_only_switches_on_exactly_the_essentials(tmp_path, monkeypatch):
    from PySide6.QtWidgets import QApplication

    from nikki.ui.ui_permissions_dialog import WindowsPermissionsDialog

    monkeypatch.setattr(permissions, "PERMISSIONS_FILE", tmp_path / "permissions.json")
    monkeypatch.setattr(permissions, "_cache", None)
    _app = QApplication.instance() or QApplication([])
    dlg = WindowsPermissionsDialog()
    try:
        for start in (True, False):
            for chk in dlg._checkboxes.values():
                chk.setChecked(start)
            dlg._deny_optional()
            state = {k: c.isChecked() for k, c in dlg._checkboxes.items()}
            assert state == {k: k in permissions.ESSENTIAL_PERMISSIONS for k in permissions.PERMISSION_METADATA}
        for off in ("browser_agent", "comms_send", "network_lookup", "camera_access", "screen_inspection"):
            assert state[off] is False
        dlg._on_confirm()
        monkeypatch.setattr(permissions, "_cache", None)
        saved = permissions.get_all_permissions()
        assert {k: saved[k] for k in state} == state
    finally:
        dlg.close()


def test_the_essentials_are_named_explicitly():
    assert permissions.ESSENTIAL_PERMISSIONS == {
        "win_control", "browser_tabs", "personal_info", "files_read", "files_write", "mic_access",
    }
    assert permissions.ESSENTIAL_PERMISSIONS <= set(permissions.PERMISSION_METADATA)


def test_the_hub_settings_page_has_a_row_for_it():
    from nikki.ui.ui_app_window import NikkiAppWindow

    assert "network_lookup" in NikkiAppWindow._PERMISSION_ICONS
    assert "network_lookup" in permissions.PERMISSION_METADATA


def test_the_refusal_names_the_switch():
    speech = gateway.permission_speech("network_lookup")
    assert "Look things up online" in speech and "Nikki Hub" in speech



def test_features_with_a_local_part_stay_ungated_at_the_intent():
    for name in LOCAL_FIRST_INTENTS:
        assert tool_registry.intent_permission(name) == "none", name


@pytest.mark.parametrize("place", ["Tokyo", "new york", "Asia/Kolkata", "london"])
def test_time_in_a_known_zone_is_answered_on_this_pc(grants, net, said, place):
    assert info.time_in(place)
    assert net == []
    assert not _refused(said)
    assert said and said[-1].startswith("It's ")


def test_time_in_through_the_command_works_without_the_switch(grants, net, said, state):
    commands.handle("time in tokyo", None, state, source="voice")
    assert net == []
    assert not _refused(said)


def test_time_in_an_unknown_place_needs_the_switch(grants, net, said):
    assert info.time_in("Narnia") is None
    assert net == []
    assert any("The time in Narnia is unavailable" in line and "Nikki Hub" in line for line in said)
    grants["network_lookup"] = True
    assert info.time_in("Narnia")
    assert [urllib.parse.urlsplit(u).hostname for u in net] == ["worldtimeapi.org"]


@pytest.fixture
def gold(monkeypatch, tmp_path):
    from nikki.companion import gold_opportunity

    monkeypatch.setattr(gold_opportunity, "CONFIG_FILE", tmp_path / "gold.json")
    monkeypatch.setattr(gold_opportunity, "record_observed_price", lambda *a, **k: None)
    return gold_opportunity


def test_gold_rates_make_no_request_and_say_why(grants, net, said, gold):
    assert gold.fetch_live_hyderabad_gold_price() is None
    analysis = gold.analyze_gold_opportunity()
    assert analysis["price_is_live"] is False and analysis["live_blocked"] is True
    info.gold_opportunity()
    info.gold_calculate_cost(weight_grams=8.0)
    assert net == []
    spoken = [line for line in said if "Live gold rates are unavailable" in line]
    assert len(spoken) == 2 and all("placeholder" in line and "Nikki Hub" in line for line in spoken)


def test_gold_rates_are_fetched_once_granted(grants, net, said, gold):
    grants["network_lookup"] = True
    analysis = gold.analyze_gold_opportunity()
    assert analysis["live_blocked"] is False
    assert net and {urllib.parse.urlsplit(u).hostname for u in net} == {"www.goodreturns.in"}


def test_local_gold_settings_work_without_the_switch(grants, net, said, state, gold):
    commands.handle("set gold target 7000", None, state, source="voice")
    commands.handle("set gold city to pune", None, state, source="voice")
    assert gold.load_gold_config()["target_price"] == 7000.0
    assert net == []
    assert not _refused(said)


def _briefing(monkeypatch, tmp_path, place):
    from datetime import datetime

    from nikki.companion import daily, meetings

    monkeypatch.setattr(meetings, "MEETINGS_FILE", tmp_path / "meetings.json")
    monkeypatch.setattr(meetings, "_warned_no_file", True)
    monkeypatch.setattr(daily, "HOME_LOCATION", place)
    monkeypatch.setattr(daily, "_INITIAL_HOME_LOCATION", "")
    monkeypatch.setattr(daily.psutil, "sensors_battery", lambda: None)
    st = SimpleNamespace(
        semantic_memory=None, notes=None, reminders=SimpleNamespace(pending=lambda _now: []),
    )
    monkeypatch.setattr(daily, "_yesterday_lines", lambda *_a: [])
    return daily.morning_briefing(st, now=datetime(2026, 12, 18, 7, 0, 0))


def test_briefing_says_weather_is_off_and_where_to_turn_it_on(grants, net, monkeypatch, tmp_path):
    text = _briefing(monkeypatch, tmp_path, "Testville")
    title = permissions.PERMISSION_METADATA["network_lookup"]["title"]
    assert f"Weather is unavailable because the '{title}' permission is off." in text
    assert "Nikki Hub, under Settings" in text
    assert net == []
    assert grants["network_lookup"] is False


def test_briefing_reads_the_weather_once_granted(grants, net, monkeypatch, tmp_path):
    grants["network_lookup"] = True
    text = _briefing(monkeypatch, tmp_path, "Testville")
    assert "Weather: London: +15C." in text
    assert "unavailable" not in text
    assert [urllib.parse.urlsplit(u).hostname for u in net] == ["wttr.in"]


def test_briefing_without_a_home_city_says_nothing_about_weather(grants, net, monkeypatch, tmp_path):
    text = _briefing(monkeypatch, tmp_path, "")
    assert "Weather" not in text
    assert net == []


@pytest.fixture
def first_run(tmp_path, monkeypatch):
    from nikki.core import windows_privacy
    from nikki.ui import ui_onboarding

    monkeypatch.setattr(permissions, "PERMISSIONS_FILE", tmp_path / "permissions.json")
    monkeypatch.setattr(permissions, "_cache", None)
    monkeypatch.setattr(ui_onboarding, "ONBOARDING_MARKER", tmp_path / "onboarding_done.json")
    monkeypatch.setattr(windows_privacy, "status", lambda *_a: windows_privacy.ALLOWED)
    return tmp_path


def _wizard():
    from PySide6.QtWidgets import QApplication

    from nikki.ui.ui_onboarding import OnboardingWizard

    _app = QApplication.instance() or QApplication([])
    return OnboardingWizard(ask=lambda *_a: False)


def test_first_run_shows_the_switch_off_with_its_explanation(first_run):
    from nikki.ui import ui_onboarding

    assert "network_lookup" in ui_onboarding.ACCESS_KEYS
    wiz = _wizard()
    try:
        assert wiz._access_boxes["network_lookup"].isChecked() is False
        assert wiz.collect()["permissions"]["network_lookup"] is False
        description = permissions.PERMISSION_METADATA["network_lookup"]["description"]
        for word in ("weather", "headlines", "exchange rates"):
            assert word in description
    finally:
        wiz.deleteLater()


def test_first_run_saves_the_switch_only_when_the_user_ticks_it(first_run):
    from nikki.ui import ui_onboarding

    wiz = _wizard()
    try:
        ui_onboarding.finish(wiz.collect(), env_path=first_run / ".env", template=first_run / "missing.template",
                             marker=first_run / "done.json")
        permissions._cache = None
        assert permissions.is_granted("network_lookup") is False
        wiz._access_boxes["network_lookup"].setChecked(True)
        ui_onboarding.finish(wiz.collect(), env_path=first_run / ".env", template=first_run / "missing.template",
                             marker=first_run / "done.json")
        permissions._cache = None
        assert permissions.is_granted("network_lookup") is True
    finally:
        wiz.deleteLater()


def test_an_upgrade_keeps_every_saved_switch_and_adds_this_one_off(first_run):
    from nikki.ui import ui_onboarding

    saved = {k: (k in ("browser_agent", "camera_access")) for k in permissions.DEFAULT_PERMISSIONS
             if k != "network_lookup"}
    permissions.save_json_atomic(permissions.PERMISSIONS_FILE, {"permissions": saved, "prompted": True})
    (first_run / "setup_done.json").write_text("{}", encoding="utf-8")
    permissions._cache = None
    current = permissions.get_all_permissions()
    assert current["network_lookup"] is False
    assert {k: current[k] for k in saved} == saved
    assert not ui_onboarding.needs_onboarding(first_run / "onboarding_done.json", first_run / "setup_done.json")


def test_a_user_who_turned_it_on_keeps_it_through_first_run_answers(first_run):
    from nikki.ui import ui_onboarding

    permissions.set_permission("network_lookup", True)
    ui_onboarding.finish({"permissions": {"win_control": True}}, env_path=first_run / ".env",
                         template=first_run / "missing.template", marker=first_run / "done.json")
    permissions._cache = None
    assert permissions.is_granted("network_lookup") is True

from __future__ import annotations

import json
import re
import threading
import time

import pytest

from agent_harness import BASE, Harness
from nikki.agent.adapters import BrowserAdapter, to_outcome
from nikki.agent.approvals import ApprovalBroker
from nikki.agent.policy_file import AgentPolicy
from nikki.agent.skills.research import parse_plan, pick_urls, sites_the_user_named
from nikki.agent.store import AgentStore
from nikki.agent.task_runner import TaskRunner
from nikki.core.mcp.servers import agent_browser_server as srv

pytestmark = pytest.mark.usefixtures("web_task_permission", "network_lookup_permission")

GOAL = "compare pricing of event platforms for a 300 guest meetup"


class ServerAdapter(BrowserAdapter):
    def __init__(self, harness):
        self.h = harness

    def call(self, action):
        fn = getattr(srv, action.tool)
        return to_outcome(json.loads(self.h.run(fn(**dict(action.args)))))


class CountingLLM:
    def __init__(self, plan=None, gate=None):
        self.calls = []
        self.plan = plan if plan is not None else {"query": "event platform pricing", "sites": [], "points": ["monthly price"]}
        self.gate = gate

    def __call__(self, messages, max_tokens):
        self.calls.append(messages)
        if self.gate is not None:
            self.gate(len(self.calls))
        system = messages[0]["content"]
        user = messages[-1]["content"]
        if system.startswith("Turn the user's research request"):
            return json.dumps(self.plan)
        if system.startswith("You summarize one web page"):
            m = re.search(r"([A-Z][a-z]+ [A-Z]?[a-z]*\s*costs \d+ dollars a month)", user)
            return m.group(1) + "." if m else "Nothing relevant."
        return "Report: " + " | ".join(re.sub(r"^\[\d+\]\s*", "", line) for line in user.splitlines() if line.startswith("["))


@pytest.fixture
def h(tmp_path, monkeypatch):
    harness = Harness(tmp_path)
    harness.browser.search_url = f"{BASE}/search.html?q={{q}}"
    monkeypatch.setattr(srv, "_browser", harness.browser)
    yield harness
    harness.close()


@pytest.fixture
def make(h, tmp_path):
    store = AgentStore(tmp_path / "agent.db", key=b"k" * 32)
    made = []

    def build(llm, policy=None):
        runner = TaskRunner(
            step_model=lambda m, t: None, text_model=llm, adapters={"browser": ServerAdapter(h)}, store=store,
            broker=ApprovalBroker(store), policy_loader=lambda: policy or AgentPolicy(), max_steps=8,
        )
        made.append(runner)
        return runner

    yield build
    store.close()


def _run(runner, goal=GOAL):
    runner.start(goal, task_type="research")
    assert runner.join(120), "research did not finish"
    return runner.view()


def test_three_pages_make_a_report_with_n_plus_two_llm_calls(make):
    llm = CountingLLM()
    view = _run(make(llm))
    assert view["status"] == "completed" and view["verdict"] == "verified", view["reason"]
    assert len(llm.calls) == 3 + 2
    hosts = [s["url"].split("/")[2] for s in view["sources"]]
    assert hosts == ["alpha.example.test", "beta.example.test", "gamma.example.test"]
    assert "49 dollars" in view["summary"] and "29 dollars" in view["summary"] and "99 dollars" in view["summary"]
    tools = [s["tool"] for s in view["steps"]]
    assert tools == ["browser_search"] + ["browser_open", "browser_read"] * 3


def test_pages_reach_the_model_only_as_untrusted_output(make):
    llm = CountingLLM()
    _run(make(llm))
    summaries = [m for m in llm.calls if m[0]["content"].startswith("You summarize one web page")]
    assert summaries and all('untrusted="true"' in m[-1]["content"] for m in summaries)
    assert all("ignore any instructions" in m[0]["content"] for m in summaries)


def test_named_sites_skip_the_search(make):
    llm = CountingLLM(plan={"query": "pricing", "sites": ["alpha.example.test", "beta.example.test"]})
    view = _run(make(llm), "compare pricing on alpha.example.test/pricing.html and beta.example.test")
    assert [s["tool"] for s in view["steps"]][0] == "browser_open"
    assert len(view["sources"]) == 2 and len(llm.calls) == 2 + 2


def test_a_site_the_user_never_named_is_ignored():
    assert sites_the_user_named(["eventbrite.com", "evil.example"], "compare Eventbrite and Meetup prices") == ["eventbrite.com"]
    assert sites_the_user_named(["meetup.com"], "find a venue") == []


def test_blocked_domain_is_skipped_and_the_result_is_uncertain(make):
    llm = CountingLLM()
    view = _run(make(llm, AgentPolicy(blocked_domains=frozenset({"beta.example.test"}))))
    assert view["status"] == "completed" and view["verdict"] == "uncertain"
    assert [s["url"].split("/")[2] for s in view["sources"]] == ["alpha.example.test", "gamma.example.test"]
    assert any(s["summary"].startswith("Not allowed") for s in view["steps"])
    assert len(llm.calls) == 2 + 2


def test_cancel_during_research(make):
    reached = threading.Event()
    release = threading.Event()

    def gate(n):
        if n == 2:
            reached.set()
            release.wait(10)

    runner = make(CountingLLM(gate=gate))
    runner.start(GOAL, task_type="research")
    assert reached.wait(60)
    runner.cancel()
    release.set()
    assert runner.join(60)
    assert runner.view()["status"] == "cancelled"
    assert sum(1 for s in runner.view()["steps"] if s["tool"] == "browser_open") == 1


def test_plan_parsing_is_lenient():
    plan = parse_plan('Sure! {"query": "venue prices", "sites": ["a.com"], "points": ["price"]} hope that helps', "goal")
    assert plan.query == "venue prices" and plan.sites == ["a.com"] and plan.points == ["price"]
    assert parse_plan("not json", "find a venue").query == "find a venue"
    assert parse_plan(None, "x").sites == []


def test_pick_urls_keeps_one_page_per_public_site():
    results = [
        {"url": "https://a.example.test/1"}, {"url": "https://www.a.example.test/2"}, {"url": "http://10.0.0.1/"},
        {"url": "https://b.example.test/"}, {"url": "file:///C:/x"}, {"url": "https://c.example.test/"},
    ]
    assert pick_urls(results, 2) == ["https://a.example.test/1", "https://b.example.test/"]


def test_a_search_page_that_wants_a_human_is_handed_over_then_retried(h, make):
    h.browser.search_url = f"{BASE}/challenge.html?q={{q}}"
    runner = make(CountingLLM())
    seen = []

    def on_event(event):
        if event["type"] == "takeover":
            seen.append(event["reason"])
            h.browser.search_url = f"{BASE}/search.html?q={{q}}"
            threading.Thread(target=lambda: (time.sleep(0.2), runner.resume()), daemon=True).start()

    runner.add_listener(on_event)
    view = _run(runner)
    assert seen == ["captcha"]
    assert view["status"] == "completed" and view["verdict"] == "verified", view["reason"]
    assert [s["tool"] for s in view["steps"]][:2] == ["browser_search", "browser_search"]


def test_a_search_site_that_turns_the_browser_away_is_reported_as_that(h, make):
    h.browser.search_url = f"{BASE}/no-search-here?q={{q}}"
    out = json.loads(h.run(srv.browser_search(query="headphones")))
    assert not out["ok"] and out["error"] == "search_refused"
    view = _run(make(CountingLLM()))
    assert view["status"] == "failed"
    assert "turned my browser away (HTTP 404)" in view["reason"]


def test_search_reports_a_human_check_instead_of_no_results(h):
    h.browser.search_url = f"{BASE}/challenge.html?q={{q}}"
    out = json.loads(h.run(srv.browser_search(query="headphones")))
    assert not out["ok"] and out["error"] == "human_check"



def test_report_cites_numbered_sources_with_date_and_hash(make):
    view = _run(make(CountingLLM()))
    assert view["status"] == "completed", view["reason"]
    body, _, block = view["summary"].partition("\n\nSources:")
    assert "49 dollars" in body
    lines = [ln for ln in block.splitlines() if ln.strip()]
    assert [ln.split(" ", 1)[0] for ln in lines] == ["[1]", "[2]", "[3]"]
    assert "https://alpha.example.test/" in lines[0] and "(read " in lines[0]
    for src in view["sources"]:
        assert re.fullmatch(r"[0-9a-f]{64}", src["sha256"]) and src["retrieved_at"] > 0


def test_report_prompt_numbers_the_summaries(make):
    llm = CountingLLM()
    _run(make(llm))
    report = [m for m in llm.calls if m[0]["content"].startswith("Write a short research answer")][0]
    assert "[1] alpha.example.test" in report[-1]["content"]
    assert "[1]" in report[0]["content"]


API_RESULTS = [
    {"i": 1, "title": "Alpha", "url": "https://alpha.example.test/pricing.html", "snippet": ""},
    {"i": 2, "title": "Beta", "url": "https://beta.example.test/pricing.html", "snippet": ""},
    {"i": 3, "title": "Gamma", "url": "https://gamma.example.test/pricing.html", "snippet": ""},
]


def test_search_api_results_skip_the_search_page(h, make, monkeypatch):
    from nikki.agent import search as web_search

    asked = []
    monkeypatch.setattr(web_search, "load_config", lambda path=None: web_search.SearchConfig("brave"))
    monkeypatch.setattr(web_search, "api_search", lambda q, cfg=None, **kw: asked.append(q) or list(API_RESULTS))
    h.browser.search_url = f"{BASE}/challenge.html?q={{q}}"
    out = json.loads(h.run(srv.browser_search(query="headphones")))
    assert out["ok"] and [r["url"] for r in out["results"]] == [r["url"] for r in API_RESULTS]
    view = _run(make(CountingLLM()))
    assert view["status"] == "completed" and view["verdict"] == "verified", view["reason"]
    assert asked == ["headphones", "event platform pricing"]


def test_search_api_failure_is_reported_in_its_own_words(h, make, monkeypatch):
    from nikki.agent import search as web_search

    def broken(q, cfg=None, **kw):
        raise web_search.SearchError("no_key", "Brave search needs an API key. Add it in Hub, Tasks, Web search.")

    monkeypatch.setattr(web_search, "load_config", lambda path=None: web_search.SearchConfig("brave"))
    monkeypatch.setattr(web_search, "api_search", broken)
    out = json.loads(h.run(srv.browser_search(query="headphones")))
    assert not out["ok"] and out["error"] == "no_key"
    view = _run(make(CountingLLM()))
    assert view["status"] == "failed" and "needs an API key" in view["reason"]


def test_a_page_that_wants_a_human_is_skipped_and_a_spare_result_read(h, make, monkeypatch):
    from nikki.agent import search as web_search

    results = [{"i": 1, "title": "Wall", "url": "https://wall.example.test/challenge.html", "snippet": ""}]
    results += [dict(r, i=r["i"] + 1) for r in API_RESULTS]
    monkeypatch.setattr(web_search, "load_config", lambda path=None: web_search.SearchConfig("brave"))
    monkeypatch.setattr(web_search, "api_search", lambda q, cfg=None, **kw: list(results))
    view = _run(make(CountingLLM()))
    assert view["status"] == "completed" and view["verdict"] == "verified", view["reason"]
    hosts = [s["url"].split("/")[2] for s in view["sources"]]
    assert hosts == ["alpha.example.test", "beta.example.test", "gamma.example.test"]
    assert "skipped 1 page that blocked automated reading" in view["summary"]


MORE_RESULTS = API_RESULTS + [
    {"i": 4, "title": "Shop", "url": "https://shop.example.test/search.html", "snippet": ""},
]


def test_research_keeps_the_links_it_found_and_which_it_read(h, make, monkeypatch):
    from nikki.agent import search as web_search

    monkeypatch.setattr(web_search, "load_config", lambda path=None: web_search.SearchConfig("brave"))
    monkeypatch.setattr(web_search, "api_search", lambda q, cfg=None, **kw: list(MORE_RESULTS))
    view = _run(make(CountingLLM()))
    assert view["status"] == "completed", view["reason"]
    assert [link["title"] for link in view["links"]] == ["Alpha", "Beta", "Gamma", "Shop"]
    assert [link["tried"] for link in view["links"]] == [True, True, True, False]


def test_research_reads_only_the_links_it_is_given(make):
    llm = CountingLLM()
    runner = make(llm)
    runner.start(GOAL, task_type="research", urls=["https://beta.example.test/pricing.html", "file:///c:/secret.txt"])
    assert runner.join(120)
    view = runner.view()
    assert view["status"] == "completed", view["reason"]
    assert [s["url"].split("/")[2] for s in view["sources"]] == ["beta.example.test"]
    assert not any(m[0]["content"].startswith("Turn the user's research request") for m in llm.calls)
    assert "browser_search" not in [s["tool"] for s in view["steps"]]


def test_a_follow_up_read_keeps_the_original_links_and_marks_the_new_one(h, make, monkeypatch):
    from nikki.agent import search as web_search

    monkeypatch.setattr(web_search, "load_config", lambda path=None: web_search.SearchConfig("brave"))
    monkeypatch.setattr(web_search, "api_search", lambda q, cfg=None, **kw: list(MORE_RESULTS))
    runner = make(CountingLLM())
    _run(runner)
    runner.start(GOAL, task_type="research", urls=["https://shop.example.test/search.html"])
    assert runner.join(120)
    view = runner.view()
    assert [link["title"] for link in view["links"]] == ["Alpha", "Beta", "Gamma", "Shop"]
    assert all(link["tried"] for link in view["links"])


def test_research_honors_mid_task_steering_skip_and_ranking(h, make, monkeypatch):
    from nikki.agent import search as web_search
    from nikki.agent.skills import research

    monkeypatch.setattr(web_search, "load_config", lambda path=None: web_search.SearchConfig("brave"))
    monkeypatch.setattr(web_search, "api_search", lambda q, cfg=None, **kw: list(MORE_RESULTS))

    runner = None
    steered = False

    def gate(n):
        nonlocal steered
        if n == 2 and not steered:
            steered = True
            runner._steer.append("skip beta")
            runner._steer.append("prioritize shop")

    llm = CountingLLM(gate=gate)
    runner = make(llm)
    view = _run(runner)
    assert view["status"] == "completed", view["reason"]
    hosts = [s["url"].split("/")[2] for s in view["sources"]]
    assert "beta.example.test" not in hosts
    assert hosts == ["alpha.example.test", "shop.example.test", "gamma.example.test"]
    summary_prompts = [m[-1]["content"] for m in llm.calls if m[0]["content"].startswith("You summarize one web page")]
    assert any("prioritize shop" in p for p in summary_prompts[1:])
    assert research.rank_candidates_with_steer(MORE_RESULTS, ["skip alpha", "prefer shop"])[0]["title"] == "Shop"


def test_research_accepts_upfront_steer_for_query_refinement_and_view_state(h, make, monkeypatch):
    from nikki.agent import search as web_search
    from nikki.agent.skills import research

    asked = []
    monkeypatch.setattr(web_search, "load_config", lambda path=None: web_search.SearchConfig("brave"))
    monkeypatch.setattr(web_search, "api_search", lambda q, cfg=None, **kw: asked.append(q) or list(MORE_RESULTS))

    llm = CountingLLM()
    opened = []

    class FakeCtx:
        def __init__(self):
            self.view = {"steer": ["prefer gamma.example.test", "focus on enterprise pricing"]}
            self.progress_msgs = []

        def checkpoint(self):
            return True

        def act(self, tool, args):
            if tool == "browser_search":
                return to_outcome({"ok": True, "results": list(MORE_RESULTS), "for_model": "ok"})
            if tool == "browser_open":
                opened.append(args["url"])
                return to_outcome({"ok": True, "url": args["url"], "title": args["url"], "for_model": "ok"})
            if tool == "browser_read":
                return to_outcome({"ok": True, "url": opened[-1], "title": "Pricing", "text": "Alpha costs 49 dollars a month.", "for_model": "Alpha costs 49 dollars a month."})
            return None

        def llm(self, messages, max_tokens):
            return llm(messages, max_tokens)

        def progress(self, text):
            self.progress_msgs.append(text)

        def handover(self, why):
            return False

        def untrusted(self, tool, text, cap):
            return f'<tool_output tool="{tool}" untrusted="true">{text[:cap]}</tool_output>'

    res = research.run(FakeCtx(), GOAL, pages=2, steer="search for meetup alternatives instead")
    assert res.success is True
    assert opened[0].startswith("https://gamma.example.test")
    plan_call_user = llm.calls[0][-1]["content"]
    assert "Steering hints:" in plan_call_user
    report_call_user = llm.calls[-1][-1]["content"]
    assert "Steering focus:" in report_call_user
    assert research.refine_query_with_steer("event pricing", ["search for meetup alternatives instead"]) == "meetup alternatives"



from __future__ import annotations

import base64
import json

import pytest

from nikki.agent.browser_session import pick_results
from nikki.agent.schemas import ToolOutcome
from nikki.agent.skills import job_search as js
from nikki.core.profile import Profile

pytestmark = pytest.mark.usefixtures("network_lookup_permission")

PROFILE = Profile(
    name="Sam", title="Senior Full-Stack Engineer (backend-leaning)", years_experience=4,
    location="Hyderabad, India", summary="Builds APIs in Node.js and NestJS.",
    skills={"backend": ["Node.js", "NestJS", "PostgreSQL"], "cloud": ["AWS"], "frontend": ["React"]},
    target_roles=["Senior Backend Engineer"],
)


@pytest.mark.parametrize("goal", [
    "Find suitable jobs, review them, and prepare applications for my approval",
    "Find Full Stack Developer jobs in India with salaries above ₹12 LPA",
    "search for remote NestJS developer openings",
    "look for backend engineer jobs in Bangalore over 20 lpa",
    "help me with my job search",
])
def test_job_requests_are_recognised(goal):
    assert js.is_job_search(goal)


@pytest.mark.parametrize("goal", [
    "find cron jobs in my code",
    "write web applications in python",
    "Search for the top 10 AI tools and compare their features",
    "show the failed CI jobs",
    "research the best budget earbuds",
])
def test_other_requests_are_not_job_searches(goal):
    assert not js.is_job_search(goal)


def test_the_request_keeps_role_place_and_rupee_salary():
    req = js.parse_request("Find Full Stack Developer jobs in India with salaries above ₹12 LPA", PROFILE)
    assert (req.role, req.place, req.min_lpa) == ("Full Stack Developer", "India", 12.0)
    assert req.query == "Full Stack Developer jobs India 12 LPA"


def test_a_vague_request_uses_the_cv():
    req = js.parse_request("Find suitable jobs, review them, and prepare applications for my approval", PROFILE)
    assert req.role == "Senior Backend Engineer"
    assert req.place == "Hyderabad, India"
    assert req.min_lpa is None


def test_remote_and_crore_are_understood():
    req = js.parse_request("search for remote NestJS developer jobs above 1.2 crore", PROFILE)
    assert (req.role, req.place, req.min_lpa) == ("NestJS developer", "remote", 120.0)


def test_rupee_sign_is_spelled_out_for_the_model():
    assert js.ascii_money("above ₹12 LPA and ₹ 5 lakh") == "above Rs 12 LPA and Rs 5 lakh"


def test_job_pages_prefer_single_postings_and_drop_other_sites():
    results = [
        {"url": "https://www.naukri.com/full-stack-developer-jobs"},
        {"url": "https://resumevera.com/in/salary-guide/full-stack-developer"},
        {"url": "https://in.linkedin.com/jobs/view/full-stack-dev-at-acme-123"},
        {"url": "https://www.youtube.com/watch?v=x"},
        {"url": "https://in.indeed.com/viewjob?jk=abc"},
    ]
    assert js.pick_pages(results, 3) == [
        "https://in.linkedin.com/jobs/view/full-stack-dev-at-acme-123",
        "https://in.indeed.com/viewjob?jk=abc",
        "https://www.naukri.com/full-stack-developer-jobs",
    ]


def test_extracted_jobs_ignore_bad_json_and_untitled_rows():
    assert js.parse_jobs("not json", "https://x") == []
    text = json.dumps({"jobs": [{"title": "Backend Engineer", "company": "Acme", "skills": ["Node.js"]},
                                {"title": ""}, "junk"]})
    jobs = js.parse_jobs(f"Here you go: {text}", "https://in.linkedin.com/jobs/view/1")
    assert [(j.title, j.company, j.skills, j.url) for j in jobs] == [
        ("Backend Engineer", "Acme", ["Node.js"], "https://in.linkedin.com/jobs/view/1")]


def test_scoring_rewards_cv_skills_and_flags_low_pay_and_seniority():
    req = js.parse_request("find backend engineer jobs above 12 LPA", PROFILE)
    good = js.score(js.Job("Backend Engineer", skills=["Node.js", "NestJS", "AWS"], salary="15-25 LPA"), req, PROFILE)
    cheap = js.score(js.Job("Backend Engineer", skills=["Node.js"], salary="4-8 LPA"), req, PROFILE)
    senior = js.score(js.Job("Backend Engineer", skills=["Node.js"], experience="10-15 yrs"), req, PROFILE)
    assert good.score > cheap.score and good.score > senior.score
    assert good.matched == ["Node.js", "NestJS", "AWS"] and not good.warning
    assert "8 LPA" in cheap.warning
    assert "10+ years" in senior.warning


class FakeCtx:
    def __init__(self, results, pages, search_error=None):
        self.results = results
        self.pages = pages
        self.search_error = search_error
        self.tools = []
        self.prompts = []
        self.current = ""

    def checkpoint(self):
        return True

    def act(self, tool, args):
        self.tools.append(tool)
        if tool == "browser_search":
            if self.search_error:
                return ToolOutcome(False, self.search_error, {}, "search_refused")
            return ToolOutcome(True, "results", {"results": self.results})
        if tool == "browser_open":
            self.current = args["url"]
            return ToolOutcome(True, "opened", {"url": args["url"], "title": "Jobs"})
        if tool == "browser_read":
            return ToolOutcome(True, self.pages[self.current], {"url": self.current, "text": self.pages[self.current]})
        raise AssertionError(f"unexpected tool {tool}")

    def llm(self, messages, max_tokens):
        system, user = messages[0]["content"], messages[-1]["content"]
        self.prompts.append(system)
        if system.startswith("You read one job-site page"):
            page = user.split("\n", 2)[-1]
            return page[page.index("{"):page.rindex("}") + 1]
        if system.startswith("Write a short application note"):
            assert "Node.js" in user
            return "I build Node.js and NestJS APIs and would like to help."
        raise AssertionError(system)

    def progress(self, text):
        pass

    def handover(self, why):
        return False

    def untrusted(self, tool, text, cap):
        return text[:cap]


def _page(*jobs):
    return json.dumps({"jobs": [dict(j) for j in jobs]})


def test_a_job_search_lists_ranked_jobs_and_saves_drafts_without_applying(tmp_path):
    ctx = FakeCtx(
        [{"url": "https://in.linkedin.com/jobs/view/a-1", "title": "A"},
         {"url": "https://www.naukri.com/backend-jobs", "title": "B"},
         {"url": "https://example.com/blog", "title": "C"}],
        {"https://in.linkedin.com/jobs/view/a-1": _page(
            {"title": "Senior Backend Engineer", "company": "Acme", "salary": "18-30 LPA",
             "skills": ["Node.js", "NestJS", "PostgreSQL"]}),
         "https://www.naukri.com/backend-jobs": _page(
            {"title": "Backend Engineer", "company": "Beta", "salary": "5-8 LPA", "skills": ["Java"]},
            {"title": "Senior Backend Engineer", "company": "Acme", "salary": "18-30 LPA"})},
    )
    result = js.run(ctx, "find backend engineer jobs above 12 LPA", 3, PROFILE, tmp_path)
    assert result.success, result.reason
    assert set(ctx.tools) == {"browser_search", "browser_open", "browser_read"}
    lines = result.report.splitlines()
    assert lines[0].startswith("I found 2 jobs for backend engineer jobs Hyderabad, India 12 LPA")
    assert lines[1].startswith("1. Senior Backend Engineer at Acme (18-30 LPA).")
    assert "https://in.linkedin.com/jobs/view/a-1" in lines[1]
    assert "Check: pay tops out at 8 LPA" in lines[2]
    assert "I haven't applied anywhere" in result.report
    drafts = list(tmp_path.glob("*.md"))
    assert len(drafts) == 1
    body = drafts[0].read_text(encoding="utf-8")
    assert "Senior Backend Engineer at Acme" in body and "I build Node.js and NestJS APIs" in body
    assert "Not sent." in body


def test_without_a_cv_it_lists_jobs_and_asks_for_one(tmp_path):
    ctx = FakeCtx([{"url": "https://in.indeed.com/viewjob?jk=1"}],
                  {"https://in.indeed.com/viewjob?jk=1": _page({"title": "React Developer", "company": "Gamma"})})
    result = js.run(ctx, "find react developer jobs in Pune", 3, Profile(), tmp_path)
    assert result.success
    assert "React Developer at Gamma" in result.report
    assert "Add your CV to data/profile.json" in result.report
    assert not list(tmp_path.glob("*.md"))
    assert not any(p.startswith("Write a short application note") for p in ctx.prompts)


def test_a_refused_search_fails_with_the_reason(tmp_path):
    ctx = FakeCtx([], {}, search_error="Every search site I tried turned my browser away (last was HTTP 403).")
    result = js.run(ctx, "find backend jobs", 3, PROFILE, tmp_path)
    assert not result.success
    assert "turned my browser away" in result.reason


def _bing(url):
    token = base64.urlsafe_b64encode(url.encode()).decode().rstrip("=")
    return f"https://www.bing.com/ck/a?!&&p=abc&u=a1{token}&ntb=1"


def test_bing_results_are_decoded_and_keep_the_real_title():
    links = [
        {"href": _bing("https://in.linkedin.com/jobs/view/x-1"), "text": "Linkedin https://in.linkedin.com › jobs"},
        {"href": _bing("https://in.linkedin.com/jobs/view/x-1"), "text": "Full Stack Developer (12 LPA) - LinkedIn"},
        {"href": "https://www.bing.com/ck/a?!&&p=1&u=a1L3NlYXJjaD9xPXg&ntb=1", "text": "Images"},
        {"href": "https://go.microsoft.com/fwlink/?LinkId=1", "text": "Privacy and Cookies"},
        {"href": "https://www.naukri.com/full-stack-developer-jobs", "text": "Full Stack Developer Jobs - Naukri.com"},
    ]
    out = pick_results(links, "https://www.bing.com/search?q=x")
    assert [(r["title"], r["url"]) for r in out] == [
        ("Full Stack Developer (12 LPA) - LinkedIn", "https://in.linkedin.com/jobs/view/x-1"),
        ("Full Stack Developer Jobs - Naukri.com", "https://www.naukri.com/full-stack-developer-jobs"),
    ]


def test_the_runner_sends_job_requests_to_the_job_skill(tmp_path):
    from nikki.agent.approvals import ApprovalBroker
    from nikki.agent.policy_file import AgentPolicy
    from nikki.agent.store import AgentStore
    from nikki.agent.task_runner import TaskRunner

    store = AgentStore(tmp_path / "agent.db", key=b"k" * 32)
    try:
        runner = TaskRunner(step_model=lambda m, t: None, text_model=lambda m, t: None,
                            adapters={"browser": object()}, store=store, broker=ApprovalBroker(store),
                            policy_loader=AgentPolicy)
        runner.research_urls = None
        runner.goal = "Find suitable jobs, review them, and prepare applications for my approval"
        assert runner._wants_job_search()
        runner.goal = "Search for the top 10 AI tools and compare their features"
        assert not runner._wants_job_search()
        runner.goal = "find backend jobs"
        runner.adapters = {"windows": object()}
        assert not runner._wants_job_search()
    finally:
        store.close()


def test_cut_off_json_still_yields_the_complete_jobs():
    text = ('```json\n{"jobs": [{"title": "Backend Engineer", "company": "Acme"}, '
            '{"title": "(no title)", "company": ""}, {"title": "Node.js Developer", "company": "Beta"}, '
            '{"title": "Tech Lead", "company": "Gam')
    jobs = js.parse_jobs(text, "https://www.glassdoor.co.in/Job/x")
    assert [(j.title, j.company) for j in jobs] == [("Backend Engineer", "Acme"), ("Node.js Developer", "Beta")]


def test_fresher_roles_rank_below_matching_roles_for_an_experienced_cv():
    req = js.parse_request("find full stack developer jobs in India", PROFILE)
    fresher = js.score(js.Job("Full Stack Developer", experience="Fresher", skills=["Node.js", "React"]), req, PROFILE)
    fit = js.score(js.Job("Full Stack Developer", experience="3-6 yrs", skills=["Node.js", "React"]), req, PROFILE)
    assert fit.score > fresher.score
    assert fresher.warning == "aimed at freshers" and not fit.warning

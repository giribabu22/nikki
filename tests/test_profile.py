"""Tests for nikki/core/profile.py (who the user is) and what it changes in
Interview Buddy and the AI reply context. The profile is optional, so the
first thing checked is that no file means no behavior change."""
import json

import pytest

from nikki.ai import llm
from nikki.companion import interview
from nikki.core import profile


SAMPLE = {
    "name": "Giri",
    "full_name": "Giri Example",
    "title": "Senior Full-Stack Engineer",
    "years_experience": 4,
    "location": "Hyderabad",
    "summary": "Backend-leaning engineer.",
    "experience": [
        {"title": "Senior Software Engineer", "company": "Sparquer", "period": "2025 - present",
         "highlights": ["Led ALMS."]},
        {"title": "Backend Lead", "company": "NavGurukul", "period": "2024 - 2025"},
    ],
    "projects": [
        {"name": "ALMS", "stack": ["NestJS", "PostgreSQL"], "summary": "Arms licensing workflow."},
        {"name": "Zuvy", "summary": "Bootcamp LMS."},
        {"name": "Access Hub"},
    ],
    "skills": {"backend": ["Node.js", "NestJS"], "cloud": ["AWS", "Node.js"]},
    "achievements": ["Best Employee 2024"],
    "interview": {"default_level": "senior", "target_roles": ["Tech Lead"], "focus_topics": ["NestJS", "aws"]},
}


@pytest.fixture
def with_profile(tmp_path, monkeypatch):
    path = tmp_path / "profile.json"
    path.write_text(json.dumps(SAMPLE), encoding="utf-8")
    monkeypatch.setattr(profile, "PROFILE_FILE", path)
    profile.reload()
    yield profile.load()
    monkeypatch.setattr(profile, "PROFILE_FILE", tmp_path / "missing.json")
    profile.reload()


@pytest.fixture
def no_profile(tmp_path, monkeypatch):
    monkeypatch.setattr(profile, "PROFILE_FILE", tmp_path / "missing.json")
    profile.reload()
    yield
    profile.reload()


# -- loading --------------------------------------------------------------


def test_missing_file_is_an_empty_profile(no_profile):
    p = profile.load()
    assert not p.is_set()
    assert p.context_lines() == []
    assert p.interview_brief() == ""
    assert p.default_level == ""


def test_corrupt_file_is_an_empty_profile(tmp_path, monkeypatch):
    path = tmp_path / "profile.json"
    path.write_text("{not json", encoding="utf-8")
    monkeypatch.setattr(profile, "PROFILE_FILE", path)
    try:
        assert not profile.reload().is_set()
    finally:
        monkeypatch.setattr(profile, "PROFILE_FILE", tmp_path / "missing.json")
        profile.reload()


def test_parses_every_section(with_profile):
    p = with_profile
    assert p.is_set()
    assert p.name == "Giri" and p.title.startswith("Senior")
    assert p.current_role.company == "Sparquer"
    assert p.project_names() == ["ALMS", "Zuvy", "Access Hub"]
    assert p.all_skills() == ["Node.js", "NestJS", "AWS"]  # deduped, order kept
    assert p.default_level == "senior"
    assert p.focus_topics == ["nestjs", "aws"]  # lowercased
    assert p.target_roles == ["Tech Lead"]


def test_bad_level_is_dropped(tmp_path, monkeypatch):
    path = tmp_path / "profile.json"
    path.write_text(json.dumps({**SAMPLE, "interview": {"default_level": "wizard"}}), encoding="utf-8")
    monkeypatch.setattr(profile, "PROFILE_FILE", path)
    try:
        assert profile.reload().default_level == ""
    finally:
        monkeypatch.setattr(profile, "PROFILE_FILE", tmp_path / "missing.json")
        profile.reload()


def test_context_lines_are_short_and_cover_the_person(with_profile):
    lines = with_profile.context_lines()
    joined = " | ".join(lines)
    assert "Senior Full-Stack Engineer" in joined and "4 years" in joined
    assert "Sparquer" in joined
    assert "ALMS" in joined and "Zuvy" in joined
    assert "Node.js" in joined
    assert "Tech Lead" in joined
    assert len(lines) <= 8


def test_interview_brief_reads_like_a_cv(with_profile):
    brief = with_profile.interview_brief()
    assert brief.startswith("Giri Example -- Senior Full-Stack Engineer (4 years' experience)")
    assert "- Senior Software Engineer, Sparquer (2025 - present): Led ALMS." in brief
    assert "- ALMS [NestJS, PostgreSQL]: Arms licensing workflow." in brief
    assert "Interviewing for: Tech Lead" in brief


# -- Interview Buddy ------------------------------------------------------


def test_parse_config_level_defaults_to_profile(with_profile):
    assert interview.parse_config("start interview node js").level == "senior"
    # a spoken level still wins
    assert interview.parse_config("start a beginner node js interview").level == "beginner"


def test_parse_config_level_default_unchanged_without_profile(no_profile):
    assert interview.parse_config("start interview").level == "intermediate"


def test_behavioral_bank_asks_about_their_projects(with_profile):
    rng = __import__("random").Random(1)
    pool = interview._bank_questions("general", 15, rng=rng, itype="behavioral")
    assert any("ALMS" in q for q in pool)
    assert any("Zuvy" in q for q in pool)
    assert any("Tech Lead" in q for q in pool)


def test_technical_bank_leaves_projects_out(with_profile):
    rng = __import__("random").Random(1)
    pool = interview._bank_questions("node.js", 15, rng=rng, itype="technical")
    assert not any("ALMS" in q for q in pool)


def test_no_profile_means_no_project_questions(no_profile):
    assert interview._profile_questions() == []
    rng = __import__("random").Random(1)
    pool = interview._bank_questions("hr", 15, rng=rng, itype="hr")
    assert not any(name in q for q in pool for name in ("ALMS", "Zuvy", "Tech Lead"))


def test_llm_prompts_carry_the_cv(with_profile, monkeypatch):
    seen = []

    def fake_chat(messages, **_kw):
        seen.append(messages[0]["content"])
        return "Okay. What does NestJS's request scope change?"

    monkeypatch.setattr(llm, "chat", fake_chat)
    config = interview.InterviewConfig(topic="nestjs", level="senior")
    interview._llm_question(config, [])
    interview._llm_feedback(config, "q", "a")
    assert len(seen) == 2
    for system in seen:
        assert "Giri Example" in system and "ALMS" in system
    # Only the question prompt carries the level: the feedback prompt is a
    # deliberately short one-line acknowledgement (see _EVALUATOR_PROMPT).
    assert "senior" in seen[0]


def test_llm_prompts_plain_without_profile(no_profile, monkeypatch):
    seen = []
    monkeypatch.setattr(llm, "chat", lambda messages, **_kw: seen.append(messages[0]["content"]) or "q?")
    interview._llm_question(interview.InterviewConfig(), [])
    assert "CV" not in seen[0]


# -- AI reply context -----------------------------------------------------


def test_build_context_includes_profile(with_profile):
    from types import SimpleNamespace
    context = llm.build_context(SimpleNamespace())
    assert context["user_name"] == "Giri"  # profile name beats NIKKI_OWNER_NAME
    formatted = llm._format_context(context)
    assert "who they are:" in formatted and "ALMS" in formatted


def test_build_context_without_profile_has_no_profile_line(no_profile):
    from types import SimpleNamespace
    context = llm.build_context(SimpleNamespace())
    assert context["profile"] == []
    assert "who they are" not in llm._format_context(context)

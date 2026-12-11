"""Tests for the Interview Dashboard's pure state (nikki/ui/ui_interview_dashboard.py's
DashboardModel) -- the interview_* bus event handlers, factored out of the
page's paint code the same way DebugHUD splits _debug_hud_lines (pure) from
show_lines (paint), per tests/test_debug_hud.py's "no real Qt widgets"
convention. InterviewPage itself (the Hub page) is not display-tested."""

from nikki.companion.interview import InterviewConfig, parse_config
from nikki.core.profile import Profile
from nikki.ui.ui_interview_dashboard import AUTO_TOPIC, DashboardModel, build_start_phrase, profile_hint


def test_setup_card_phrase_round_trips_through_parse_config():
    config = parse_config(build_start_phrase("system design", "lead", "technical", 30))
    assert (config.topic, config.level, config.itype, config.duration_min) == ("system design", "lead", "technical", 30)
    config = parse_config(build_start_phrase("leadership", "senior", "behavioral", 5))
    assert (config.topic, config.level, config.itype) == ("leadership", "senior", "behavioral")
    auto = parse_config(build_start_phrase(AUTO_TOPIC, "beginner", "coding", 15))
    assert (auto.topic, auto.level, auto.itype) == ("general", "beginner", "coding")


def test_profile_hint_names_the_configured_preferences():
    hint = profile_hint(Profile(name="Sam", default_level="senior", focus_topics=["aws", "redis"]))
    assert "senior" in hint and "aws, redis" in hint
    assert "profile.json" in profile_hint(Profile())


def test_header_and_status_show_the_planned_areas():
    model = DashboardModel()
    config = InterviewConfig(level="senior", itype="mixed", areas=["experience", "node.js"])
    model.on_started(config, None, total=4)
    assert "your projects, node.js" in model.header
    model.on_question(index=1, total=4, question="Q?", area="node.js")
    assert model.status.endswith("node.js")


def test_on_started_sets_header_and_resets_previous_session():
    model = DashboardModel()
    model.history = ["stale entry from a previous session"]
    model.summary = "stale summary"

    config = InterviewConfig(topic="python", level="senior", itype="technical")
    model.on_started(config, "You struggled with generators.", total=4)

    assert "Senior python technical" in model.header
    assert "You struggled with generators." in model.header
    assert model.history == []
    assert model.summary is None
    assert model.extension_enabled is False


def test_on_question_resets_the_current_turn():
    model = DashboardModel()
    model.answer = "leftover from last question"
    model.feedback = "leftover feedback"

    model.on_question(index=1, total=4, question="How does the GIL work?")

    assert model.question == "How does the GIL work?"
    assert model.status == "Nikki is asking question 2 of 4"
    assert model.answer == ""
    assert model.feedback == ""


def test_awaiting_extension_enables_keep_answering():
    model = DashboardModel()
    model.on_awaiting_extension(index=0)
    assert model.extension_enabled is True


def test_on_answer_disables_extension_and_shows_transcribed_text():
    model = DashboardModel()
    model.on_awaiting_extension(index=0)
    model.on_answer(index=0, question="Q?", answer="what Nikki actually heard")
    assert model.answer == "what Nikki actually heard"
    assert model.extension_enabled is False


def test_on_answer_empty_shows_a_placeholder_not_a_blank():
    model = DashboardModel()
    model.on_answer(index=0, question="Q?", answer="")
    assert model.answer == "(no answer given)"


def test_on_feedback_appends_a_history_entry():
    model = DashboardModel()
    model.on_question(index=0, total=2, question="What is a closure?")
    model.on_answer(index=0, question="What is a closure?", answer="A function with captured state.")
    model.on_feedback(index=0, feedback="Got it, noted. Let's move to the next one.")

    assert len(model.history) == 1
    assert "What is a closure?" in model.history[0]
    assert "A function with captured state." in model.history[0]
    assert "Got it, noted." in model.history[0]


def test_on_ended_unscored_session_shows_honest_banner_not_a_fake_score():
    model = DashboardModel()
    model.on_ended({"score": None, "scored_by": None, "strengths": [], "weak_areas": []})
    assert "Unscored practice session" in model.summary
    assert "NIKKI_LLM_API_KEY" in model.summary


def test_on_ended_scored_session_shows_the_real_score():
    model = DashboardModel()
    model.on_ended({
        "score": 82,
        "scored_by": "llm",
        "strengths": ["clear explanations"],
        "weak_areas": ["edge cases"],
    })
    assert "82" in model.summary
    assert "clear explanations" in model.summary
    assert "edge cases" in model.summary


def test_hint_pause_and_skip_states():
    from nikki.ui.ui_interview_dashboard import practice_again_phrase

    model = DashboardModel()
    model.on_started(InterviewConfig(topic="redis"), None, total=2)
    assert model.live
    model.on_question(index=0, total=2, question="Q?", area="redis")
    model.on_listening(index=0)
    assert model.listening
    model.on_hint(index=0, hint="Here's a nudge: TTLs.")
    assert model.hint.startswith("Here's a nudge") and not model.listening
    model.on_paused(index=0)
    assert model.paused and "ready" in model.status
    model.on_resumed(index=0)
    assert not model.paused
    model.on_answer(index=0, question="Q?", answer="", skipped=True)
    model.on_feedback(index=0, feedback="No problem, let's move on.")
    assert model.answer == "(skipped)" and model.history_titles[0] == "Question 1 · redis · skipped"

    record = {"topic": "redis", "level": "senior", "type": "technical", "duration_min": 30, "score": 70,
              "scored_by": "heuristic", "skipped": [True, False], "hints": [0, 1],
              "suggestions": ["Review eviction policies.", "Switch on the AI brain (Hub, Brain page) ..."]}
    model.on_ended(record)
    assert not model.live
    assert "Skipped: 1 · Hints used: 1" in model.summary
    assert "Review eviction policies." in model.summary and "AI brain" not in model.summary
    assert parse_config(practice_again_phrase(record)).topic == "redis"
    assert parse_config(practice_again_phrase({**record, "topic": "general"})).topic == "general"


def test_format_elapsed():
    from nikki.ui.ui_interview_dashboard import format_elapsed

    assert format_elapsed(0) == "0:00" and format_elapsed(75.9) == "1:15"

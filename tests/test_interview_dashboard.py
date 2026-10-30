"""Tests for the Interview Dashboard's pure state (nikki/ui_interview_dashboard.py's
DashboardModel) -- the interview_* bus event handlers, factored out of the
QDialog paint code the same way DebugHUD splits _debug_hud_lines (pure) from
show_lines (paint), per tests/test_debug_hud.py's "no real Qt widgets"
convention. InterviewDashboard itself (the QDialog) is not display-tested."""
from types import SimpleNamespace

from nikki.companion.interview import InterviewConfig
from nikki.ui.ui_interview_dashboard import DashboardModel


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

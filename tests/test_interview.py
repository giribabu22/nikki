"""Tests for nikki/interview.py -- Interview Buddy.

Covers the pure parts (config parsing, heuristic feedback/summary, store
round-trip, recall_line) and the offline (no LLM key) end-to-end loop, using
the same listen_fn/say_fn injection style as tests/test_games.py.
"""
import random

from nikki import interview, llm


def _clear_env(monkeypatch):
    monkeypatch.delenv("NIKKI_LLM_API_KEY", raising=False)


class Scripted:
    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = 0

    def __call__(self):
        if self.calls < len(self.replies):
            reply = self.replies[self.calls]
            self.calls += 1
            return reply
        return "a reasonably detailed answer with several words in it"


# -- parse_config -------------------------------------------------------


def test_parse_config_defaults():
    config = interview.parse_config("start interview")
    assert config.topic == "general"
    assert config.level == "intermediate"
    assert config.itype == "mixed"
    assert config.duration_min == 15


def test_parse_config_extracts_topic_level_type_duration():
    config = interview.parse_config("start a 30 minute senior node js technical interview")
    assert config.topic == "node.js"
    assert config.level == "senior"
    assert config.itype == "technical"
    assert config.duration_min == 30


def test_parse_config_system_design_implies_type():
    config = interview.parse_config("mock system design interview")
    assert config.topic == "system design"
    assert config.itype == "system design"


def test_parse_config_duration_snaps_to_nearest_slot():
    assert interview.parse_config("interview for 20 minutes").duration_min == 15
    assert interview.parse_config("interview for 50 minutes").duration_min == 60


def test_question_count_known_and_unknown_duration():
    assert interview.question_count(5) == 2
    assert interview.question_count(15) == 4
    assert interview.question_count(999) == 4  # unmapped falls back to the 15-min default


# -- heuristics -----------------------------------------------------------


def test_heuristic_feedback_scales_with_answer_length():
    assert "didn't catch" in interview._heuristic_feedback("")
    assert "start" in interview._heuristic_feedback("not much").lower()
    assert "solid" in interview._heuristic_feedback("a b c d e f g h i j k").lower()


def test_heuristic_summary_shape():
    summary = interview._heuristic_summary(interview.InterviewConfig(), ["a b c d e f g h i j k l m n o p"])
    assert 0 <= summary["overall_score"] <= 100
    assert isinstance(summary["strengths"], list)
    assert isinstance(summary["weak_areas"], list)


# -- InterviewStore ---------------------------------------------------------


def test_store_round_trip(tmp_path):
    path = tmp_path / "interviews.json"
    store = interview.InterviewStore(path)
    assert store.sessions() == []
    store.add_session({"topic": "python", "score": 80, "weak_areas": ["generators"]})

    reloaded = interview.InterviewStore(path)
    assert len(reloaded.sessions()) == 1
    assert reloaded.sessions()[0]["topic"] == "python"


def test_recall_line_no_history(tmp_path):
    store = interview.InterviewStore(tmp_path / "interviews.json")
    assert store.recall_line("python") is None


def test_recall_line_references_last_weak_area():
    store = interview.InterviewStore.__new__(interview.InterviewStore)
    store._path = None
    store._sessions = [{"topic": "python", "weak_areas": ["error handling"]}]
    line = store.recall_line("python")
    assert "error handling" in line


def test_recall_line_no_weak_areas_still_encourages():
    store = interview.InterviewStore.__new__(interview.InterviewStore)
    store._path = None
    store._sessions = [{"topic": "python", "weak_areas": []}]
    line = store.recall_line("python")
    assert "python" in line


def test_weakest_topic_no_history():
    store = interview.InterviewStore.__new__(interview.InterviewStore)
    store._path = None
    store._sessions = []
    assert store.weakest_topic() is None


def test_weakest_topic_picks_lowest_average():
    store = interview.InterviewStore.__new__(interview.InterviewStore)
    store._path = None
    store._sessions = [
        {"topic": "python", "score": 90},
        {"topic": "python", "score": 80},
        {"topic": "react", "score": 40},
        {"topic": "aws", "score": 70},
    ]
    assert store.weakest_topic() == "react"


def test_revision_config_no_history():
    store = interview.InterviewStore.__new__(interview.InterviewStore)
    store._path = None
    store._sessions = []
    assert store.revision_config() is None


def test_revision_config_replays_last_session_short():
    store = interview.InterviewStore.__new__(interview.InterviewStore)
    store._path = None
    store._sessions = [
        {"topic": "react", "level": "senior", "type": "technical", "score": 50},
    ]
    config = store.revision_config()
    assert config.topic == "react"
    assert config.level == "senior"
    assert config.itype == "technical"
    assert config.duration_min == 5  # a short refresher, not a full session


def test_stats_empty_and_populated():
    store = interview.InterviewStore.__new__(interview.InterviewStore)
    store._path = None
    store._sessions = []
    assert store.stats()["total"] == 0

    store._sessions = [
        {"topic": "python", "score": 60},
        {"topic": "python", "score": 80},
    ]
    stats = store.stats()
    assert stats["total"] == 2
    assert stats["avg_score"] == 70
    assert stats["last_score"] == 80
    assert stats["topics_practiced"] == ["python"]


def test_describe_stats_empty_prompts_to_start():
    store = interview.InterviewStore.__new__(interview.InterviewStore)
    store._path = None
    store._sessions = []
    assert "start interview" in interview.describe_stats(store)


# -- run_interview (offline / no LLM key) -----------------------------------


def test_run_interview_offline_uses_bank_and_persists(tmp_path, monkeypatch):
    _clear_env(monkeypatch)
    assert llm.available() is False

    said = []
    store = interview.InterviewStore(tmp_path / "interviews.json")
    config = interview.InterviewConfig(topic="python", level="beginner", itype="technical", duration_min=5)

    record = interview.run_interview(
        config,
        Scripted(["I would use a generator", "not sure"]),
        said.append,
        store,
        rng=random.Random(0),
    )

    assert len(record["questions"]) == interview.question_count(5) == 2
    assert len(record["answers"]) == 2
    assert len(record["feedback"]) == 2
    assert 0 <= record["score"] <= 100
    assert record["topic"] == "python"
    assert record["level"] == "beginner"
    assert store.sessions() == [record]
    # every question actually got spoken
    assert sum(1 for line in said if line in record["questions"]) == 2


def test_run_interview_offline_never_repeats_a_question_in_session(tmp_path, monkeypatch):
    _clear_env(monkeypatch)
    store = interview.InterviewStore(tmp_path / "interviews.json")
    config = interview.InterviewConfig(topic="react", duration_min=15)
    record = interview.run_interview(
        config, Scripted([]), lambda *_a: None, store, rng=random.Random(1)
    )
    assert len(record["questions"]) == len(set(record["questions"]))


def test_run_interview_includes_recall_hint_in_opener(tmp_path, monkeypatch):
    _clear_env(monkeypatch)
    said = []
    store = interview.InterviewStore(tmp_path / "interviews.json")
    config = interview.InterviewConfig(topic="python", duration_min=5)
    interview.run_interview(config, Scripted([]), said.append, store, recall_hint="You struggled with X.")
    assert said[0].startswith("You struggled with X.")

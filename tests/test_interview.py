"""Tests for nikki/companion/interview.py -- Interview Buddy.

Covers the pure parts (config parsing, heuristic feedback/summary, store
round-trip, recall_line) and the offline (no LLM key) end-to-end loop, using
the same listen_fn/say_fn injection style as tests/test_games.py.
"""
import random

from nikki.ai import llm
from nikki.companion import interview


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


def test_heuristic_feedback_is_a_plain_acknowledgment_not_a_quality_judgment():
    # word count alone can't grade content, so the offline feedback must
    # never claim "good"/"solid" -- only that it did or didn't catch a reply.
    assert "didn't catch" in interview._heuristic_feedback("")
    assert interview._heuristic_feedback("not much", rng=random.Random(0)) in interview._ACK_PHRASES
    assert interview._heuristic_feedback("a b c d e f g h i j k", rng=random.Random(1)) in interview._ACK_PHRASES
    for phrase in interview._ACK_PHRASES:
        assert "good" not in phrase.lower()
        assert "solid" not in phrase.lower()


def test_heuristic_feedback_varies_across_calls():
    # a real interviewer doesn't say the exact same acknowledgment after
    # every single answer -- this was the single most "reading from a
    # script" tell in the fully offline path.
    rng = random.Random(42)
    replies = {interview._heuristic_feedback("a fine answer", rng=rng) for _ in range(20)}
    assert len(replies) > 1


def test_heuristic_summary_is_honestly_unscored():
    summary = interview._heuristic_summary(interview.InterviewConfig(), ["a b c d e f g h i j k l m n o p"])
    assert summary["overall_score"] is None
    assert summary["scored_by"] is None
    assert isinstance(summary["strengths"], list) and summary["strengths"] == []
    assert isinstance(summary["weak_areas"], list) and summary["weak_areas"] == []
    assert "NIKKI_LLM_API_KEY" in summary["suggestions"][0]


# -- _wants_to_continue -----------------------------------------------------


def test_wants_to_continue_detects_trailing_cue():
    assert interview._wants_to_continue("I used a hash map for lookups, wait, one more thing")
    assert interview._wants_to_continue("that's my answer actually")


def test_wants_to_continue_false_for_plain_answer():
    assert not interview._wants_to_continue("I would use a generator to save memory")
    assert not interview._wants_to_continue("")
    assert not interview._wants_to_continue(None)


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
        {"topic": "python", "score": 90, "scored_by": "llm"},
        {"topic": "python", "score": 80, "scored_by": "llm"},
        {"topic": "react", "score": 40, "scored_by": "llm"},
        {"topic": "aws", "score": 70, "scored_by": "llm"},
    ]
    assert store.weakest_topic() == "react"


def test_weakest_topic_ignores_unscored_practice_sessions():
    store = interview.InterviewStore.__new__(interview.InterviewStore)
    store._path = None
    store._sessions = [
        {"topic": "react", "score": None, "scored_by": None},
        {"topic": "python", "score": 90, "scored_by": "llm"},
    ]
    # react has no scored session at all, so it can't be picked as
    # "weakest" off a fabricated number -- python is the only real signal.
    assert store.weakest_topic() == "python"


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
        {"topic": "python", "score": 60, "scored_by": "llm"},
        {"topic": "python", "score": 80, "scored_by": "llm"},
    ]
    stats = store.stats()
    assert stats["total"] == 2
    assert stats["scored_total"] == 2
    assert stats["avg_score"] == 70
    assert stats["last_score"] == 80
    assert stats["topics_practiced"] == ["python"]


def test_stats_unscored_sessions_dont_pollute_the_average():
    store = interview.InterviewStore.__new__(interview.InterviewStore)
    store._path = None
    store._sessions = [
        {"topic": "python", "score": None, "scored_by": None},
        {"topic": "python", "score": 90, "scored_by": "llm"},
    ]
    stats = store.stats()
    assert stats["total"] == 2
    assert stats["scored_total"] == 1
    assert stats["avg_score"] == 90


def test_describe_stats_empty_prompts_to_start():
    store = interview.InterviewStore.__new__(interview.InterviewStore)
    store._path = None
    store._sessions = []
    assert "start interview" in interview.describe_stats(store)


def test_describe_stats_all_unscored_says_so():
    store = interview.InterviewStore.__new__(interview.InterviewStore)
    store._path = None
    store._sessions = [{"topic": "python", "score": None, "scored_by": None}]
    text = interview.describe_stats(store)
    assert "none were scored" in text
    assert "NIKKI_LLM_API_KEY" in text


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
    # no LLM key -- an honest session reports no score rather than a
    # word-count-derived fake one.
    assert record["score"] is None
    assert record["scored_by"] is None
    assert record["topic"] == "python"
    assert record["level"] == "beginner"
    assert store.sessions() == [record]
    # every question actually got spoken
    assert sum(1 for line in said if line in record["questions"]) == 2
    assert "NIKKI_LLM_API_KEY" in said[-1]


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


# -- "keep going" extension --------------------------------------------------


def test_run_interview_extends_answer_on_trailing_voice_cue(tmp_path, monkeypatch):
    _clear_env(monkeypatch)
    store = interview.InterviewStore(tmp_path / "interviews.json")
    config = interview.InterviewConfig(topic="python", duration_min=5)  # 2 questions
    listen = Scripted(["wait, one moment", "here is the rest of it", "question two answer"])

    record = interview.run_interview(config, listen, lambda *_a: None, store, rng=random.Random(2))

    assert listen.calls == 3
    assert record["answers"][0] == "wait, one moment here is the rest of it"
    assert record["answers"][1] == "question two answer"


def test_run_interview_extend_check_fn_triggers_extension(tmp_path, monkeypatch):
    _clear_env(monkeypatch)
    store = interview.InterviewStore(tmp_path / "interviews.json")
    config = interview.InterviewConfig(topic="python", duration_min=5)
    listen = Scripted(["plain first answer", "extra bit added manually", "second question answer"])
    seen = {"n": 0}

    def extend_check():
        seen["n"] += 1
        return seen["n"] == 1  # request an extension exactly once, on the first check

    record = interview.run_interview(
        config, listen, lambda *_a: None, store, extend_check_fn=extend_check, rng=random.Random(3)
    )

    assert record["answers"][0] == "plain first answer extra bit added manually"
    assert record["answers"][1] == "second question answer"


def test_await_extension_with_bus_waits_for_the_grace_window_then_gives_up():
    # without this wait, "interview_awaiting_extension" only ever fired
    # AFTER the decision to extend was already made some other way -- a
    # button that only becomes clickable once the decision is already
    # locked in can never be what triggers the extension.
    bus = RecordingBus()
    calls = {"n": 0}

    def extend_check_fn():
        calls["n"] += 1
        return False

    result = interview._await_extension(
        "a plain answer", extend_check_fn, bus.publish, index=0, bus_present=True, grace_s=0.05
    )

    assert result is False
    assert calls["n"] > 1  # actually polled repeatedly during the wait, not just once
    assert bus.events[0][0] == "interview_awaiting_extension"


def test_await_extension_with_bus_returns_as_soon_as_the_button_is_clicked():
    bus = RecordingBus()
    calls = {"n": 0}

    def extend_check_fn():
        calls["n"] += 1
        return calls["n"] >= 2  # "clicked" on the second poll

    result = interview._await_extension(
        "a plain answer", extend_check_fn, bus.publish, index=0, bus_present=True, grace_s=5.0
    )

    assert result is True
    assert calls["n"] == 2  # returned the moment the click was seen, not after the full grace window


def test_await_extension_without_a_bus_is_a_single_instant_check():
    # no live dashboard could ever receive the click without a bus, so
    # waiting would just be a pointless stall -- and this keeps every
    # caller/test that doesn't wire a bus exactly as fast as before this
    # grace window existed.
    calls = {"n": 0}

    def extend_check_fn():
        calls["n"] += 1
        return False

    result = interview._await_extension(
        "a plain answer", extend_check_fn, lambda *_a, **_k: None, index=0, bus_present=False, grace_s=5.0
    )

    assert result is False
    assert calls["n"] == 1


def test_run_interview_extension_button_can_trigger_without_a_voice_cue(tmp_path, monkeypatch):
    # the core bug this fixes: previously the button could never be what
    # STARTED an extension, only ride along after a trailing voice cue
    # already decided one was happening.
    _clear_env(monkeypatch)
    store = interview.InterviewStore(tmp_path / "interviews.json")
    config = interview.InterviewConfig(topic="python", duration_min=5)  # 2 questions
    bus = RecordingBus()
    listen = Scripted([
        "a plain answer, nothing special",
        "extra bit from the button click",
        "second question answer",
    ])
    polls = {"n": 0}

    def extend_check_fn():
        polls["n"] += 1
        return polls["n"] == 1  # "clicked" on the very first poll of the session

    record = interview.run_interview(
        config, listen, lambda *_a: None, store, bus=bus,
        extend_check_fn=extend_check_fn, extension_grace_s=0.05, rng=random.Random(11),
    )

    assert record["answers"][0] == "a plain answer, nothing special extra bit from the button click"
    assert "interview_awaiting_extension" in [name for name, _ in bus.events]


def test_run_interview_caps_extensions_per_answer(tmp_path, monkeypatch):
    _clear_env(monkeypatch)
    store = interview.InterviewStore(tmp_path / "interviews.json")
    config = interview.InterviewConfig(topic="python", duration_min=5)  # 2 questions
    listen = Scripted(["a1", "a2", "a3", "b1", "b2", "b3"])

    interview.run_interview(
        config, listen, lambda *_a: None, store, extend_check_fn=lambda: True, rng=random.Random(4)
    )

    # 1 initial answer + at most 2 extensions per question, for 2 questions.
    assert listen.calls == 6


# -- bus events for the live dashboard ---------------------------------------


class RecordingBus:
    def __init__(self):
        self.events: list[tuple[str, dict]] = []

    def publish(self, event_name, **payload):
        self.events.append((event_name, payload))


def test_run_interview_publishes_bus_events_in_order(tmp_path, monkeypatch):
    _clear_env(monkeypatch)
    store = interview.InterviewStore(tmp_path / "interviews.json")
    config = interview.InterviewConfig(topic="python", duration_min=5)  # 2 questions
    bus = RecordingBus()

    interview.run_interview(
        config, Scripted(["first answer", "second answer"]), lambda *_a: None, store, bus=bus,
        rng=random.Random(5),
    )

    names = [name for name, _ in bus.events]
    assert names[0] == "interview_started"
    assert names[-1] == "interview_ended"
    # one full question/listening/answer/thinking/feedback cycle per question
    assert names.count("interview_question") == 2
    assert names.count("interview_answer") == 2
    assert names.count("interview_feedback") == 2
    # events for a given question stay in the right relative order
    q0 = [i for i, n in enumerate(names) if n == "interview_question"][0]
    a0 = [i for i, n in enumerate(names) if n == "interview_answer"][0]
    f0 = [i for i, n in enumerate(names) if n == "interview_feedback"][0]
    assert q0 < a0 < f0


def test_run_interview_without_bus_is_unaffected(tmp_path, monkeypatch):
    # bus is optional -- existing non-UI callers/tests must keep working.
    _clear_env(monkeypatch)
    store = interview.InterviewStore(tmp_path / "interviews.json")
    config = interview.InterviewConfig(topic="python", duration_min=5)
    record = interview.run_interview(config, Scripted([]), lambda *_a: None, store, rng=random.Random(6))
    assert len(record["questions"]) == 2


# -- feeling more like a real interviewer, not a quiz script -----------------


def test_opener_is_personalized_with_owner_name(tmp_path, monkeypatch):
    _clear_env(monkeypatch)
    store = interview.InterviewStore(tmp_path / "interviews.json")
    config = interview.InterviewConfig(topic="python", duration_min=5)
    said = []
    interview.run_interview(config, Scripted([]), said.append, store, rng=random.Random(8))
    assert interview.OWNER_NAME in said[0]


def test_opener_and_closing_vary_across_sessions(tmp_path, monkeypatch):
    # a human interviewer doesn't open/close every single session with the
    # exact same sentence -- confirm the pools actually have more than one
    # entry and that different seeds can produce different lines.
    assert len(interview._OPENER_TEMPLATES) > 1
    assert len(interview._CLOSING_UNSCORED_TEMPLATES) > 1
    _clear_env(monkeypatch)
    openers = set()
    for seed in range(10):
        store = interview.InterviewStore(tmp_path / f"interviews_{seed}.json")
        config = interview.InterviewConfig(topic="python", duration_min=5)
        said = []
        interview.run_interview(config, Scripted([]), said.append, store, rng=random.Random(seed))
        openers.add(said[0])
    assert len(openers) > 1


def test_run_interview_routes_questions_and_feedback_through_ask_and_react_fns(tmp_path, monkeypatch):
    # commands.py wires ask_fn/react_fn to give questions and reactions a
    # different delivery pace than the opener/closing -- confirm run_interview
    # actually calls them instead of always falling back to say_fn.
    _clear_env(monkeypatch)
    store = interview.InterviewStore(tmp_path / "interviews.json")
    config = interview.InterviewConfig(topic="python", duration_min=5)  # 2 questions
    said, asked, reacted = [], [], []

    interview.run_interview(
        config, Scripted([]), said.append, store,
        ask_fn=asked.append, react_fn=reacted.append, rng=random.Random(9),
    )

    assert len(asked) == 2  # one per question
    assert len(reacted) == 2  # one per feedback
    assert len(said) == 2  # only the opener and closing go through say_fn directly


def test_run_interview_defaults_ask_and_react_to_say_fn(tmp_path, monkeypatch):
    # ask_fn/react_fn are optional -- omitting them must behave exactly as
    # before (everything through say_fn), so existing callers are unaffected.
    _clear_env(monkeypatch)
    store = interview.InterviewStore(tmp_path / "interviews.json")
    config = interview.InterviewConfig(topic="python", duration_min=5)
    said = []
    interview.run_interview(config, Scripted([]), said.append, store, rng=random.Random(10))
    # opener + 2 questions + 2 feedback lines + closing = 6 lines, all via say_fn
    assert len(said) == 6


def test_llm_question_receives_the_full_conversation_for_followups(monkeypatch):
    # the interviewer needs to see what the candidate actually SAID (not
    # just the list of questions already asked) to react to it and follow
    # up naturally, the way a real interviewer does.
    captured = {}

    def fake_chat(messages, **kwargs):
        captured["messages"] = messages
        return "Given that, how would you scale it?"

    monkeypatch.setattr(interview.llm, "chat", fake_chat)
    config = interview.InterviewConfig(topic="system design")
    transcript = [{"question": "How would you design a URL shortener?", "answer": "I'd hash the URL and store it in a key-value store."}]

    result = interview._llm_question(config, transcript)

    assert result == "Given that, how would you scale it?"
    user_content = captured["messages"][1]["content"]
    assert "How would you design a URL shortener?" in user_content
    assert "I'd hash the URL and store it in a key-value store." in user_content


def test_llm_question_first_question_has_no_prior_transcript(monkeypatch):
    captured = {}

    def fake_chat(messages, **kwargs):
        captured["messages"] = messages
        return "Tell me about a project you're proud of."

    monkeypatch.setattr(interview.llm, "chat", fake_chat)
    config = interview.InterviewConfig(topic="general")

    interview._llm_question(config, [])

    assert "first question" in captured["messages"][1]["content"].lower()


# -- newer topics, type inference, repeat guard, stats trend --------------


def test_parse_config_new_topics_and_implied_types():
    assert interview.parse_config("start a nest js interview").topic == "nestjs"
    assert interview.parse_config("interview me on serverless").topic == "serverless"
    assert interview.parse_config("mock lambda interview").topic == "serverless"
    assert interview.parse_config("start a redis interview").topic == "redis"
    assert interview.parse_config("practice a docker interview").topic == "docker"
    assert interview.parse_config("start a typescript interview").topic == "typescript"
    config = interview.parse_config("start a leadership interview")
    assert config.topic == "leadership" and config.itype == "behavioral"
    config = interview.parse_config("start a devops interview")
    assert config.topic == "devops" and config.itype == "technical"
    # "lead" alone is still the LEVEL, not the leadership topic
    config = interview.parse_config("start a lead node js interview")
    assert config.level == "lead" and config.topic == "node.js"


def test_every_topic_has_a_bank_and_concepts():
    for topic in interview.TOPICS:
        if topic == "general":
            continue
        assert topic in interview._QUESTION_BANK, topic
        assert topic in interview._TOPIC_CONCEPTS, topic
        assert topic in interview._TOPIC_ALIASES.values(), topic


def test_senior_sessions_lead_with_harder_questions():
    rng = random.Random(3)
    pool = interview._bank_questions("node.js", 2, rng=rng, level="senior")
    harder = set(interview._SENIOR_BANK["node.js"])
    assert any(q in harder for q in pool)
    # a beginner session that fits in the base bank never sees them (a
    # longer one borrows them only after the base and general pools run out)
    beginner = interview._bank_questions("node.js", 4, rng=random.Random(3), level="beginner")
    assert not any(q in harder for q in beginner)


def test_is_repeat_catches_the_same_question_again():
    transcript = [{"question": "How does the event loop handle I/O in Node.js?", "answer": "x"}]
    assert interview._is_repeat("How does the event loop handle I/O in Node.js?", transcript)
    assert interview._is_repeat("Fair enough. How does the event loop handle I/O in Node.js?", transcript)
    assert not interview._is_repeat("What's the difference between nextTick and setImmediate?", transcript)
    assert interview._is_repeat("", transcript)


def test_llm_question_retries_once_on_a_repeat(monkeypatch):
    replies = iter(["Same question again?", "A brand new question about streams?"])
    calls = []

    def fake_chat(messages, **_kw):
        calls.append(messages)
        return next(replies)

    monkeypatch.setattr(llm, "chat", fake_chat)
    transcript = [{"question": "Same question again?", "answer": "yes"}]
    got = interview._llm_question(interview.InterviewConfig(topic="node.js"), transcript)
    assert got == "A brand new question about streams?"
    assert len(calls) == 2
    assert "already asked" in calls[1][-1]["content"]


def test_llm_question_gives_up_after_two_repeats(monkeypatch):
    monkeypatch.setattr(llm, "chat", lambda messages, **_kw: "Same question again?")
    transcript = [{"question": "Same question again?", "answer": "yes"}]
    assert interview._llm_question(interview.InterviewConfig(), transcript) is None


def test_offline_loop_never_asks_the_same_question_twice(tmp_path, monkeypatch):
    _clear_env(monkeypatch)
    store = interview.InterviewStore(tmp_path / "i.json")
    config = interview.InterviewConfig(topic="redis", duration_min=60)  # 15 questions, 4 in the bank
    record = interview.run_interview(config, Scripted([]), lambda _t: None, store, rng=random.Random(0))
    assert len(record["questions"]) == 15
    assert len(set(record["questions"])) == 15


def test_trend_and_best_topic(tmp_path):
    store = interview.InterviewStore(tmp_path / "i.json")
    assert store.trend() is None
    store._sessions = [
        {"topic": "redis", "score": 30}, {"topic": "redis", "score": 35}, {"topic": "aws", "score": 40},
        {"topic": "aws", "score": 70}, {"topic": "aws", "score": 75}, {"topic": "redis", "score": 80},
    ]
    assert store.trend() == "improving"
    assert store.best_topic() in ("aws", "redis")
    assert store.weakest_topic() != store.best_topic()
    store._sessions = [{"topic": "x", "score": 80}, {"topic": "x", "score": 40}]
    assert store.trend() == "slipping"
    store._sessions = [{"topic": "x", "score": 50}, {"topic": "x", "score": 52}]
    assert store.trend() == "steady"


def test_describe_stats_mentions_trend_and_topics(tmp_path):
    store = interview.InterviewStore(tmp_path / "i.json")
    store._sessions = [
        {"topic": "redis", "score": 30}, {"topic": "aws", "score": 40},
        {"topic": "aws", "score": 75}, {"topic": "aws", "score": 80},
    ]
    line = interview.describe_stats(store)
    assert "trending up" in line
    assert "Strongest topic: aws" in line and "work on: redis" in line


def test_recall_line_mentions_a_strength_when_there_is_one(tmp_path):
    store = interview.InterviewStore(tmp_path / "i.json")
    store._sessions = [{"topic": "aws", "score": 60, "strengths": ["IAM"], "weak_areas": ["autoscaling"]}]
    line = store.recall_line("aws")
    assert "IAM" in line and "autoscaling" in line


def test_topics_line_lists_every_topic():
    line = interview.topics_line()
    for topic in interview.TOPICS:
        if topic != "general":
            assert topic in line
    assert "senior" in line

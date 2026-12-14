import threading
from nikki.ai.conversation import (
    _AMBIENT_KEEP_S,
    _MAX_TURNS,
    _MERGE_WINDOW_S,
    _REPLY_WINDOW_S,
    ConversationContext,
)

class TestRollingWindow:
    def test_add_user_records_turn(self):
        ctx = ConversationContext()
        ctx.add_user("hello")
        assert ctx.recent_user_text(1) == ["hello"]

    def test_add_assistant_in_history(self):
        ctx = ConversationContext()
        ctx.add_user("hi")
        ctx.add_assistant("Hey there!")
        h = ctx.build_history()
        roles = [m["role"] for m in h]
        assert "assistant" in roles

    def test_window_trims_to_max(self):
        ctx = ConversationContext()
        for i in range(_MAX_TURNS + 5):
            ctx.add_user(f"msg {i}")
        history = ctx.build_history()
        assert len(history) == _MAX_TURNS
        assert history[-1]["content"] == f"msg {_MAX_TURNS + 4}"

    def test_blank_assistant_excluded(self):
        ctx = ConversationContext()
        ctx.add_user("good")
        ctx.add_assistant("")
        h = ctx.build_history()
        assert all(m["content"] for m in h)

    def test_is_empty_on_init(self):
        assert ConversationContext().is_empty()

    def test_not_empty_after_add(self):
        ctx = ConversationContext()
        ctx.add_user("hi")
        assert not ctx.is_empty()

    def test_clear_resets(self):
        ctx = ConversationContext()
        ctx.add_user("test")
        ctx.add_spoken("Hi there.")
        ctx.clear()
        assert ctx.is_empty()

    def test_history_order(self):
        ctx = ConversationContext()
        ctx.add_user("first")
        ctx.add_assistant("reply")
        ctx.add_user("second")
        h = ctx.build_history()
        assert h[0]["content"] == "first"
        assert h[2]["content"] == "second"

    def test_recent_user_text_n(self):
        ctx = ConversationContext()
        ctx.add_user("alpha")
        ctx.add_assistant("ok")
        ctx.add_user("beta")
        assert ctx.recent_user_text(1) == ["beta"]
        assert ctx.recent_user_text(2) == ["alpha", "beta"]


class TestAddSpoken:
    def test_back_to_back_lines_merge_into_one_turn(self):
        ctx = ConversationContext()
        ctx.add_user("tell me a story", now=99.0)
        ctx.add_spoken("Once upon a time.", now=100.0)
        ctx.add_spoken("The end.", now=104.0)
        assert ctx.build_history() == [
            {"role": "user", "content": "tell me a story"},
            {"role": "assistant", "content": "Once upon a time. The end."},
        ]

    def test_merge_window_follows_the_latest_sentence(self):
        ctx = ConversationContext()
        ctx.add_user("tell me a long one", now=99.0)
        for i in range(4):
            ctx.add_spoken(f"S{i}.", now=100.0 + i * (_MERGE_WINDOW_S - 1))
        assert [m["content"] for m in ctx.build_history()][1:] == ["S0. S1. S2. S3."]

    def test_unanswered_ambient_lines_stay_out_of_the_conversation(self):
        ctx = ConversationContext()
        ctx.add_spoken("Careful with that window!", now=100.0)
        ctx.add_spoken("Whoa, that window moved!", now=100.0 + _MERGE_WINDOW_S + 1)
        assert ctx.is_empty()

    def test_only_the_latest_ambient_line_joins_when_answered(self):
        ctx = ConversationContext()
        ctx.add_spoken("Nice song!", now=100.0)
        ctx.add_spoken("Want a stretch break?", now=100.0 + _MERGE_WINDOW_S + 1)
        ctx.add_user("sure", now=130.0)
        assert [m["content"] for m in ctx.build_history()] == ["Want a stretch break?", "sure"]

    def test_a_stale_ambient_line_is_dropped(self):
        ctx = ConversationContext()
        ctx.add_spoken("Nice song!", now=100.0)
        ctx.add_user("what's the weather", now=100.0 + _AMBIENT_KEEP_S + 1)
        assert [m["content"] for m in ctx.build_history()] == ["what's the weather"]

    def test_a_late_line_after_the_reply_window_is_ambient(self):
        ctx = ConversationContext()
        ctx.add_user("thanks", now=100.0)
        ctx.add_spoken("Reminder: stretch.", now=100.0 + _REPLY_WINDOW_S + 1)
        assert [m["role"] for m in ctx.build_history()] == ["user"]

    def test_a_user_turn_always_starts_a_new_assistant_turn(self):
        ctx = ConversationContext()
        ctx.add_spoken("Weather where?", now=100.0)
        ctx.add_user("Hyderabad", now=101.0)
        ctx.add_spoken("Sunny, 31 degrees.", now=102.0)
        assert [m["role"] for m in ctx.build_history()] == ["assistant", "user", "assistant"]

    def test_blank_line_ignored(self):
        ctx = ConversationContext()
        ctx.add_spoken("   ")
        assert ctx.is_empty()


class TestThreadSafety:
    def test_concurrent_adds_no_corruption(self):
        ctx = ConversationContext()
        errors = []
        def _add(n):
            try:
                for i in range(20):
                    ctx.add_user(f"t{n}m{i}")
            except Exception as e:
                errors.append(e)
        threads = [threading.Thread(target=_add, args=(i,)) for i in range(5)]
        for t in threads: t.start()
        for t in threads: t.join()
        assert not errors
        assert len(ctx.build_history()) <= _MAX_TURNS



class TestPersistence:
    def test_turns_survive_a_restart(self, tmp_path):
        path = tmp_path / "conversation.jsonl"
        ctx = ConversationContext(path)
        ctx.add_user("I have a python interview friday", now=10.0)
        ctx.add_spoken("Ooh, want to practice?", now=12.0)
        again = ConversationContext(path)
        assert [m["content"] for m in again.build_history()] == [
            "I have a python interview friday",
            "Ooh, want to practice?",
        ]

    def test_a_reloaded_turn_never_merges_with_a_new_line(self, tmp_path):
        path = tmp_path / "conversation.jsonl"
        ConversationContext(path).add_user("hello", now=10.0)
        again = ConversationContext(path)
        again.add_spoken("Nice song!", now=11.0)
        assert [m["role"] for m in again.build_history()] == ["user"]

    def test_clear_wipes_the_file_too(self, tmp_path):
        path = tmp_path / "conversation.jsonl"
        ctx = ConversationContext(path)
        ctx.add_user("hello")
        ctx.clear()
        assert ConversationContext(path).is_empty()

    def test_forget_today_keeps_older_days(self, tmp_path):
        ctx = ConversationContext(tmp_path / "conversation.jsonl")
        ctx.add_user("old")
        ctx.add_user("new")
        ctx._turns[0].at -= 3 * 86400
        assert ctx.forget_today() == 1
        assert [m["content"] for m in ctx.build_history()] == ["[3 days ago] old"]


class TestGapMarkers:
    def test_old_and_resumed_turns_are_marked(self):
        ctx = ConversationContext()
        ctx.add_user("I have an interview friday")
        ctx.add_user("it went well!")
        ctx._turns[0].at -= 2 * 86400
        ctx._turns[1].at -= 600
        history = [m["content"] for m in ctx.build_history()]
        assert history[0] == "[2 days ago] I have an interview friday"
        assert history[1].startswith("[2 days later] ")

    def test_a_fresh_conversation_has_no_markers(self):
        ctx = ConversationContext()
        ctx.add_user("hi")
        ctx.add_user("how are you")
        assert [m["content"] for m in ctx.build_history()] == ["hi", "how are you"]


class TestTurnDroppedCallback:
    """Phase 2: a turn _trim() permanently drops from the live window is
    handed to on_turn_dropped -- NikkiState wires this to episodic_memory
    (kind "conversation"), which is what llm.py's talked_about reads back,
    so a dropped topic survives past the window instead of vanishing."""

    def test_dropped_user_turns_are_reported_oldest_first(self):
        dropped = []
        ctx = ConversationContext(on_turn_dropped=dropped.append)
        for i in range(_MAX_TURNS + 3):
            ctx.add_user(f"msg {i}")

        assert [t.text for t in dropped] == ["msg 0", "msg 1", "msg 2"]
        assert all(t.role == "user" for t in dropped)

    def test_assistant_turns_are_never_reported(self):
        dropped = []
        ctx = ConversationContext(on_turn_dropped=dropped.append)
        for i in range(_MAX_TURNS + 3):
            ctx.add_user(f"q{i}")
            ctx.add_assistant(f"a{i}")

        assert dropped and all(t.role == "user" for t in dropped)

    def test_nothing_is_reported_before_the_cap_is_reached(self):
        dropped = []
        ctx = ConversationContext(on_turn_dropped=dropped.append)
        for i in range(_MAX_TURNS):
            ctx.add_user(f"msg {i}")
        assert dropped == []

    def test_a_raising_callback_does_not_break_trimming(self):
        def boom(_turn):
            raise RuntimeError("disk full")

        ctx = ConversationContext(on_turn_dropped=boom)
        for i in range(_MAX_TURNS + 3):
            ctx.add_user(f"msg {i}")

        history = ctx.build_history()
        assert len(history) == _MAX_TURNS
        assert history[-1]["content"] == f"msg {_MAX_TURNS + 2}"

    def test_no_callback_configured_is_the_existing_behaviour(self):
        ctx = ConversationContext()
        for i in range(_MAX_TURNS + 3):
            ctx.add_user(f"msg {i}")
        assert len(ctx.build_history()) == _MAX_TURNS


class TestCrossDayContinuity:
    def test_pre_gap_paired_assistant_turn_retained_across_session_gap(self):
        import time

        now = time.time()
        ctx = ConversationContext()
        ctx.add_assistant("Want to practice a mock interview?")
        ctx.add_user("yeah let's do that")
        ctx.add_assistant("Great, I'll queue a question.")
        ctx.add_user("ready now")
        ctx._turns[0].at = now - 5 * 3600
        ctx._turns[1].at = now - 5 * 3600 + 10
        ctx._turns[2].at = now - 5 * 3600 + 20
        ctx._turns[3].at = now

        history = ctx.build_history(now=now)
        contents = [m["content"] for m in history]
        roles = [m["role"] for m in history]
        assert roles == ["assistant", "user", "user"]
        assert any("Want to practice a mock interview?" in c for c in contents)
        assert any("yeah let's do that" in c for c in contents)
        assert not any("queue a question" in c for c in contents)

    def test_max_chars_accounts_for_gap_marker_prefix_lengths(self):
        import time

        now = time.time()
        ctx = ConversationContext()
        ctx.add_user("first older message")
        ctx.add_user("second older message")
        ctx.add_user("recent message")
        ctx._turns[0].at = now - 3 * 86400
        ctx._turns[1].at = now - 2 * 86400
        ctx._turns[2].at = now - 60

        max_chars = 65
        history = ctx.build_history(now=now, max_chars=max_chars)
        total_chars = sum(len(m["content"]) for m in history)
        assert total_chars <= max_chars
        assert history[-1]["content"].endswith("recent message")

    def test_rolling_summary_generated_and_persisted_past_max_turns(self, tmp_path):
        path = tmp_path / "conversation.jsonl"
        ctx = ConversationContext(path)
        for i in range(_MAX_TURNS + 4):
            ctx.add_user(f"topic item {i}")
        assert ctx.rolling_summary()
        assert "topic item 0" in ctx.rolling_summary()

        history = ctx.build_history()
        assert len(history) == _MAX_TURNS
        assert history[0]["role"] == "system"
        assert "topic item 0" in history[0]["content"]

        reloaded = ConversationContext(path)
        assert reloaded.rolling_summary() == ctx.rolling_summary()
        assert len(reloaded.build_history()) == _MAX_TURNS

    def test_add_spoken_pairs_slow_reply_past_90s(self):
        ctx = ConversationContext()
        ctx.add_user("explain how async works", now=100.0)
        ctx.add_spoken("Async runs an event loop.", now=240.0)  # 140s later (>90s, <_REPLY_WINDOW_S)
        assert ctx.build_history() == [
            {"role": "user", "content": "explain how async works"},
            {"role": "assistant", "content": "Async runs an event loop."},
        ]

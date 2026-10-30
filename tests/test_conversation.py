import threading
import pytest
from nikki.ai.conversation import _MAX_TURNS, _MERGE_WINDOW_S, ConversationContext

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
        assert history[-1]["content"] == f"msg {_MAX_TURNS + 4}"  # oldest dropped, newest kept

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
        ctx.add_user("tell me a story")
        ctx.add_spoken("Once upon a time.", now=100.0)
        ctx.add_spoken("The end.", now=104.0)
        assert ctx.build_history() == [
            {"role": "user", "content": "tell me a story"},
            {"role": "assistant", "content": "Once upon a time. The end."},
        ]

    def test_merge_window_follows_the_latest_sentence(self):
        ctx = ConversationContext()
        for i in range(4):  # a long reply: each sentence restarts the window
            ctx.add_spoken(f"S{i}.", now=100.0 + i * (_MERGE_WINDOW_S - 1))
        assert [m["content"] for m in ctx.build_history()] == ["S0. S1. S2. S3."]

    def test_lines_far_apart_are_separate_turns(self):
        ctx = ConversationContext()
        ctx.add_spoken("Nice song!", now=100.0)
        ctx.add_spoken("Reminder: stretch.", now=100.0 + _MERGE_WINDOW_S + 1)
        assert [m["content"] for m in ctx.build_history()] == ["Nice song!", "Reminder: stretch."]

    def test_a_user_turn_always_starts_a_new_assistant_turn(self):
        ctx = ConversationContext()
        ctx.add_spoken("Weather where?", now=100.0)
        ctx.add_user("Hyderabad")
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


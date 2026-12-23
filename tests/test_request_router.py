from __future__ import annotations

from types import SimpleNamespace

import pytest

from nikki.ai import request_router as rr
from nikki.automation import ai_routing_eval, commands, routing_eval
from nikki.core.intents import REGISTRY


def _tool(name, **args):
    return lambda model, messages, tools, timeout: {"tool_calls": [{"function": {"name": name, "arguments": args}}]}


def _chat(model, messages, tools, timeout):
    return {"content": "CHAT"}


def _decide(text, fn):
    return rr.decide(text, model="fake", chat_fn=fn, require_loaded=False)


class _Threads:
    def __init__(self):
        self.opened = []

    def open(self, kind, question, context=None):
        self.opened.append((kind, question, context))


@pytest.fixture
def state():
    return SimpleNamespace(threads=_Threads(), journal=None, orchestrator=None, bus=None)


@pytest.fixture
def on(monkeypatch):
    monkeypatch.setenv("NIKKI_AI_FIRST", "true")
    monkeypatch.setattr(rr, "router_model", lambda refresh=False: "fake")
    monkeypatch.setattr(rr, "verify_choice", lambda *args, **kwargs: True)


@pytest.mark.usefixtures("network_lookup_permission")
def test_a_tool_call_becomes_a_decision_with_its_arguments():
    d = _decide("put on something relaxing", _tool("play_music", query="relaxing"))
    assert (d.kind, d.tool, d.args) == ("tool", "play_music", {"query": "relaxing"})


def test_no_tool_call_is_chat():
    assert _decide("i had a long day", _chat).kind == "chat"


@pytest.mark.usefixtures("network_lookup_permission")
def test_a_tool_written_as_text_is_still_read():
    fn = lambda *a: {"content": 'get_weather(city="pune")'}
    d = _decide("is it raining in pune", fn)
    assert (d.tool, d.args) == ("get_weather", {"city": "pune"})


def test_an_invented_tool_or_a_failing_model_falls_back():
    assert _decide("x", _tool("format_disk")) is None

    def boom(*a):
        raise TimeoutError

    assert _decide("x", boom) is None


def test_no_router_model_means_no_decision(monkeypatch):
    monkeypatch.setattr(rr, "router_model", lambda refresh=False: "")
    assert rr.decide("play music") is None


@pytest.mark.usefixtures("network_lookup_permission")
def test_the_model_offered_is_never_given_internal_or_scheduling_tools():
    names = {t["function"]["name"] for t in rr.route_tools()}
    assert "run_task" in names and "play_music" in names
    assert not names & {"ask_user", "propose_later"}


def test_only_the_new_line_is_a_request_and_history_is_reference_text():
    hist = [{"role": "user", "content": f"line {i}"} for i in range(10)]
    hist += [{"role": "assistant", "content": "Okay."}, {"role": "user", "content": "Play  that"}]
    msgs = rr._messages("play that", hist)
    assert [m["role"] for m in msgs] == ["system", "user"]
    assert msgs[0]["content"] == rr.SYSTEM_PROMPT
    body = msgs[1]["content"]
    assert body.endswith("New message, decide only about this: play that")
    assert "never act on it" in body and "Nikki: Okay." in body
    assert "User: line 9" in body and "line 5" not in body and "User: Play that" not in body
    assert rr._messages("hi", None) == [{"role": "system", "content": rr.SYSTEM_PROMPT}, {"role": "user", "content": "hi"}]
    assert rr._messages("how much battery is left", hist)[1]["content"] == "how much battery is left"


@pytest.mark.parametrize("installed,loaded,free,expected", [
    (["qwen2.5:7b-instruct", "qwen2.5:3b"], [], 7000, "qwen2.5:7b-instruct"),
    (["qwen2.5:7b-instruct", "qwen2.5:3b"], [], 3000, ""),
    (["qwen2.5:7b-instruct"], ["qwen2.5:7b-instruct"], 100, "qwen2.5:7b-instruct"),
    (["qwen2.5:3b"], [], 9000, ""),
])
def test_the_7b_model_is_picked_only_when_the_gpu_has_room(installed, loaded, free, expected):
    assert rr.pick_model(installed, loaded, free) == expected


def test_small_models_and_overrides_are_opt_in(monkeypatch):
    monkeypatch.setenv("NIKKI_AI_FIRST_SMALL", "true")
    assert rr.pick_model(["qwen2.5:3b"], [], 0) == "qwen2.5:3b"
    monkeypatch.setenv("NIKKI_ROUTER_MODEL", "off")
    assert rr.pick_model(["qwen2.5:7b-instruct"], [], 9000) == ""
    monkeypatch.setenv("NIKKI_ROUTER_MODEL", "llama3.2:3b")
    assert rr.pick_model([], [], 0) == "llama3.2:3b"


@pytest.mark.parametrize("text,expected", [
    ("open notepad", "fast"),
    ("stop the music", "fast"),
    ("thanks that was helpful", "social"),
    ("can you fire up vs code for me", None),
    ("do i need an umbrella today", None),
])
def test_standard_commands_and_social_lines_skip_the_model(text, expected):
    assert rr.pre_route(text) == expected


def _plan(spoken, tool, **args):
    return rr.plan(spoken, rr.Decision("tool", tool, args))


def test_a_clear_request_runs_like_the_spoken_command():
    step = _plan("remind me to stretch in 30 minutes", "set_reminder", text="stretch in 30 minutes")
    assert (step.action, step.intent) == ("run", "REMIND_ONESHOT")
    assert _plan("can you fire up vs code for me", "open_app", app_name="vs code").action == "run"
    assert _plan("it's too loud", "control_volume", action="down").intent == "SYSTEM_VOLUME_DOWN"


def test_creating_something_without_being_asked_to_asks_first():
    assert _plan("i don't feel like working", "set_reminder", text="work").action == "ask"
    assert _plan("my sister is visiting", "run_task", goal="plan visit").action == "ask"


def test_when_the_keywords_agree_it_runs_without_asking():
    assert _plan("jot down that the wifi password is on the fridge", "add_note",
                 text="the wifi password is on the fridge").action == "run"


def test_unmapped_tools_hand_back_to_the_keyword_path():
    assert rr.plan("x", rr.Decision("chat")).action == "chat"
    assert rr.plan("x", rr.Decision("tool", "no_such_tool", {})).action == "unmapped"


def test_route_dispatches_the_mapped_command_with_the_users_source(monkeypatch, state, on):
    monkeypatch.setattr(rr, "decide", lambda text, history=None: rr.Decision("tool", "get_weather", {"city": "pune"}))
    seen = []
    monkeypatch.setattr(REGISTRY, "dispatch", lambda st, text, browser=None, source="voice": seen.append((text, source)) or object())
    assert rr.route(state, "is it going to pour in pune", source="text") is True
    assert seen == [("weather in pune", "text")]


def test_route_asks_and_opens_a_confirm_thread(monkeypatch, state, on):
    said = []
    monkeypatch.setattr("nikki.interaction.tts.say", lambda text, *a, **k: said.append(text))
    monkeypatch.setattr(rr, "decide", lambda text, history=None: rr.Decision("tool", "set_reminder", {"text": "work"}))
    monkeypatch.setattr(REGISTRY, "dispatch", lambda *a, **k: pytest.fail("must not run before the user says yes"))
    assert rr.route(state, "i don't feel like working") is True
    kind, question, ctx = state.threads.opened[0]
    assert question == said[0] == "Do you want me to set a timed reminder?"
    assert ctx["pending_intent"] == "REMIND_ONESHOT" and ctx["text"].startswith("remind me to")


def test_route_hands_back_on_chat_fallback_and_when_off(monkeypatch, state, on):
    monkeypatch.setattr(rr, "decide", lambda text, history=None: rr.Decision("chat"))
    assert rr.route(state, "what do you think about remote work") is False
    monkeypatch.setattr(rr, "decide", lambda text, history=None: None)
    assert rr.route(state, "what do you think about remote work") is False
    monkeypatch.setenv("NIKKI_AI_FIRST", "false")
    monkeypatch.setattr(rr, "decide", lambda *a, **k: pytest.fail("off means no model call"))
    assert rr.route(state, "do i need an umbrella") is False


def test_route_never_runs_a_high_risk_intent(monkeypatch, state, on):
    from nikki.core.intents import Risk

    monkeypatch.setattr(rr, "decide", lambda text, history=None: rr.Decision("tool", "lock_workstation", {}))
    intent = REGISTRY.get("SYSTEM_LOCK")
    monkeypatch.setattr(intent, "risk", Risk.HIGH)
    monkeypatch.setattr(REGISTRY, "dispatch", lambda *a, **k: pytest.fail("high risk must go back to the keyword path"))
    assert rr.route(state, "i'm heading out, make it safe") is False


def test_handle_tries_the_router_before_the_keyword_path(monkeypatch, state):
    monkeypatch.setenv("NIKKI_AI_FIRST", "true")
    calls = []
    monkeypatch.setattr(rr, "route_outcome", lambda *a, **k: calls.append(a[1]) or rr.HANDLED)
    monkeypatch.setattr(REGISTRY, "dispatch", lambda *a, **k: pytest.fail("router handled it"))
    full = SimpleNamespace(**vars(state), muted=False, conversation=None, emotion=None, reflector=None)
    monkeypatch.setattr(commands, "_resolve_open_thread", lambda *a: False)
    monkeypatch.setattr(commands.llm, "detect_distress", lambda t: None)
    monkeypatch.setattr(commands.history, "record", lambda t: None)
    commands.handle("do i need an umbrella today", None, full, source="text")
    assert calls == ["do i need an umbrella today"]


def test_every_labelled_case_scores_with_a_perfect_fake_model():
    cases = routing_eval.load_cases(routing_eval.Path(__file__).parent / "fixtures" / "ai_routing_cases.jsonl")
    assert len(cases) >= 180
    results = ai_routing_eval.evaluate(cases[:5], lambda text: rr.Decision("chat"))
    assert all(r.new == r.old for r in results)


def _calls(*pairs):
    return lambda model, messages, tools, timeout: {
        "tool_calls": [{"function": {"name": n, "arguments": a}} for n, a in pairs]}


def test_several_tool_calls_become_several_steps_in_order():
    d = _decide("open notepad and snap it right",
                _calls(("open_app", {"app_name": "notepad"}), ("snap_window", {"app_name": "notepad", "side": "right"})))
    assert [t for t, _a in d.steps()] == ["open_app", "snap_window"]
    assert [p.intent for p in rr.plan_all("open notepad and snap it right", d)] == ["OPEN_APP", "WINDOW_SNAP"]


@pytest.mark.usefixtures("network_lookup_permission")
def test_invented_tools_are_dropped_and_steps_are_capped_at_three():
    d = _decide("x", _calls(("format_disk", {}), *[("get_weather", {"city": c}) for c in "abcd"]))
    assert d.tool == "get_weather" and len(d.steps()) == 3


def test_a_time_word_alone_is_not_a_request_to_act():
    d = rr.Decision("tool", "set_reminder", {"text": "prepare for the demo in 30 minutes"})
    assert rr.plan("i'm so stressed about tomorrow's demo", d).action == "ask"
    assert rr.plan("remind me in 30 minutes to prepare for the demo", d).action == "run"
    assert rr.plan("nudge me in half an hour to prepare for the demo", d).action == "run"
    assert rr.plan("my mom keeps reminding me to prepare for the demo", d).action == "ask"


def test_route_runs_every_step_with_the_users_source(monkeypatch, state, on):
    monkeypatch.setattr(rr, "decide", lambda text, history=None: rr.Decision(
        "tool", "get_weather", {"city": "pune"},
        calls=[("get_weather", {"city": "pune"}), ("play_music", {"query": "jazz"})]))
    seen = []
    monkeypatch.setattr(REGISTRY, "dispatch",
                        lambda st, text, browser=None, source="voice": seen.append((text, source)) or object())
    assert rr.route(state, "weather in pune and then play jazz", source="text") is True
    assert [s for _t, s in seen] == ["text", "text"] and seen[0][0] == "weather in pune"


def test_route_runs_the_clear_steps_then_asks_about_the_rest(monkeypatch, state, on):
    said = []
    monkeypatch.setattr("nikki.interaction.tts.say", lambda text, *a, **k: said.append(text))
    monkeypatch.setattr(rr, "decide", lambda text, history=None: rr.Decision(
        "tool", "play_music", {"query": "jazz"},
        calls=[("play_music", {"query": "jazz"}), ("lock_workstation", {})]))
    seen = []
    monkeypatch.setattr(REGISTRY, "dispatch", lambda st, text, **k: seen.append(text) or object())
    assert rr.route(state, "play jazz, i'm off in a bit") is True
    assert len(seen) == 1
    assert state.threads.opened and state.threads.opened[0][2]["pending_intent"] == "SYSTEM_LOCK"


def test_a_high_risk_step_hands_the_whole_request_back(monkeypatch, state, on):
    from nikki.core.intents import Risk

    monkeypatch.setattr(REGISTRY.get("SYSTEM_LOCK"), "risk", Risk.HIGH)
    monkeypatch.setattr(rr, "decide", lambda text, history=None: rr.Decision(
        "tool", "play_music", {"query": "jazz"}, calls=[("play_music", {"query": "jazz"}), ("lock_workstation", {})]))
    monkeypatch.setattr(REGISTRY, "dispatch", lambda *a, **k: pytest.fail("nothing runs"))
    assert rr.route(state, "play jazz and lock up") is False


def test_multi_step_cases_score_with_a_perfect_fake_model():
    cases = routing_eval.load_cases(routing_eval.Path(__file__).parent / "fixtures" / "ai_routing_cases.jsonl")
    multi = [c for c in cases if "steps" in c]
    assert len(multi) >= 20
    out = ai_routing_eval.evaluate_multi(multi[:1], lambda text: rr.Decision(
        "tool", "open_app", {"app_name": "vs code"},
        calls=[("open_app", {"app_name": "vs code"}), ("snap_window", {"app_name": "vs code", "side": "left"})]))
    assert out[0].ok


def test_a_plain_list_command_runs_but_a_story_about_someone_else_asks():
    todo = rr.Decision("tool", "add_todo", {"text": "renew passport"})
    assert rr.plan("add renew passport to my tasks", todo).action == "run"
    assert rr.plan("put call the bank on my to-do list", todo).action == "run"
    assert rr.plan("my boss keeps adding tasks to my list", todo).action == "ask"
    note = rr.Decision("tool", "add_note", {"text": "the meeting moved to friday"})
    assert rr.plan("note that the meeting moved to friday", note).action == "run"


def test_run_task_preserves_structured_goal_and_kind_without_regex_roundtrip(monkeypatch, state, on):
    from nikki.agent import control

    seen = []
    monkeypatch.setattr(control, "start", lambda st, goal, kind=None, urls=None: seen.append((goal, kind, urls)) or (True, "On it."))
    monkeypatch.setattr("nikki.agent.everyday._say", lambda text: None)
    monkeypatch.setattr("nikki.agent.everyday.audit.record", lambda *a, **k: None)
    monkeypatch.setattr(REGISTRY, "dispatch", lambda *a, **k: pytest.fail("run_task should hand off directly without regex dispatch"))
    monkeypatch.setattr(rr, "decide", lambda text, history=None: rr.Decision(
        "tool", "run_task", {"goal": "Compare Sony WH-1000XM5 prices on Amazon", "kind": "interactive"}))

    assert rr.route(state, "compare Sony WH-1000XM5 prices on Amazon") is True
    assert seen == [("Compare Sony WH-1000XM5 prices on Amazon", "interactive", None)]


def test_multiple_run_task_steps_are_consolidated_into_one_task_runner_call(monkeypatch, state, on):
    from nikki.agent import control

    seen = []
    monkeypatch.setattr(control, "start", lambda st, goal, kind=None, urls=None: seen.append((goal, kind)) or (True, "On it."))
    monkeypatch.setattr("nikki.agent.everyday._say", lambda text: None)
    monkeypatch.setattr("nikki.agent.everyday.audit.record", lambda *a, **k: None)
    monkeypatch.setattr(rr, "decide", lambda text, history=None: rr.Decision(
        "tool", "run_task", {"goal": "research laptops"},
        calls=[("run_task", {"goal": "research laptops"}), ("run_task", {"goal": "compare them on Amazon"})]))

    assert rr.route(state, "research laptops and compare them on Amazon") is True
    assert seen == [("research laptops; then compare them on Amazon", "interactive")]


def test_route_pauses_mid_plan_with_remaining_steps_and_continue_plan_resumes(monkeypatch, state, on):
    said = []
    monkeypatch.setattr("nikki.interaction.tts.say", lambda text, *a, **k: said.append(text))
    monkeypatch.setattr(rr, "decide", lambda text, history=None: rr.Decision(
        "tool", "set_reminder", {"text": "stretch"},
        calls=[
            ("set_reminder", {"text": "stretch"}),
            ("play_music", {"query": "lofi"}),
            ("lock_workstation", {}),
        ]))
    dispatched = []
    monkeypatch.setattr(REGISTRY, "dispatch", lambda st, text, browser=None, source="voice": dispatched.append((text, source)) or object())

    # "i don't feel like working" does not ask for a reminder -> pauses at step 0
    assert rr.route(state, "i don't feel like working", source="text") is True
    assert dispatched == []
    _kind, _q, ctx = state.threads.opened[0]
    assert ctx["pending_intent"] == "REMIND_ONESHOT"
    assert [s["intent"] for s in ctx["remaining_steps"]] == ["PLAY_MUSIC", "SYSTEM_LOCK"]

    # After user confirms step 0, continue_plan runs PLAY_MUSIC and pauses at SYSTEM_LOCK
    state.threads.opened.clear()
    assert rr.continue_plan(state, ctx["remaining_steps"], source="text") is True
    assert len(dispatched) == 1 and dispatched[0][1] == "text"
    assert state.threads.opened and state.threads.opened[0][2]["pending_intent"] == "SYSTEM_LOCK"


def test_route_preserves_steps_after_later_ask(monkeypatch, state, on):
    said = []
    monkeypatch.setattr("nikki.interaction.tts.say", lambda text, *a, **k: said.append(text))
    monkeypatch.setattr(rr, "decide", lambda text, history=None: rr.Decision(
        "tool", "play_music", {"query": "jazz"},
        calls=[
            ("play_music", {"query": "jazz"}),
            ("lock_workstation", {}),
            ("get_weather", {"city": "pune"}),
        ]))
    monkeypatch.setattr(REGISTRY, "dispatch", lambda st, text, **k: object())

    assert rr.route(state, "play jazz, i'm off in a bit") is True
    assert state.threads.opened
    ctx = state.threads.opened[0][2]
    assert ctx["pending_intent"] == "SYSTEM_LOCK"
    assert [s["intent"] for s in ctx["remaining_steps"]] == ["WEATHER_LOCATION"]


def test_asked_run_task_saves_tool_and_args_on_confirm_thread(monkeypatch, state, on):
    monkeypatch.setattr("nikki.interaction.tts.say", lambda *a, **k: None)
    monkeypatch.setattr(rr, "decide", lambda text, history=None: rr.Decision(
        "tool", "run_task", {"goal": "Compare hotel prices in Goa", "kind": "interactive"}))

    assert rr.route(state, "my sister is visiting") is True
    ctx = state.threads.opened[0][2]
    assert ctx["pending_intent"] == "AGENT_TASK"
    assert ctx["tool"] == "run_task"
    assert ctx["args"] == {"goal": "Compare hotel prices in Goa", "kind": "interactive"}


def test_refers_re_matches_it_and_includes_history():
    hist = [{"role": "user", "content": "play jazz"}, {"role": "assistant", "content": "Playing jazz."}]
    msgs = rr._messages("play it again", hist)
    assert "never act on it" in msgs[1]["content"]
    assert "User: play jazz" in msgs[1]["content"]


def test_plan_all_collapses_dangling_web_open_into_interactive_task():
    d = rr.Decision(
        "tool",
        "run_task",
        {"goal": "best budget earbuds", "kind": "research"},
        calls=[
            ("run_task", {"goal": "best budget earbuds", "kind": "research"}),
            ("open_app", {"app_name": ""}),
        ],
    )
    plans = rr.plan_all("Research the best budget earbuds, then open the second link", d)
    assert len(plans) == 1
    assert plans[0].intent == "AGENT_TASK"
    assert plans[0].tool == "run_task"
    assert plans[0].args["kind"] == "interactive"
    assert "second link" in plans[0].args["goal"]


@pytest.mark.parametrize("profile,expected", [("low", 6144), ("balanced", 8192), ("high", 8192)])
def test_context_tokens_honors_resource_profile(monkeypatch, profile, expected):
    monkeypatch.delenv("NIKKI_ROUTER_NUM_CTX", raising=False)
    monkeypatch.setenv("NIKKI_PERFORMANCE_PROFILE", profile)
    assert rr.context_tokens() == expected


def test_context_tokens_honors_valid_override_and_ignores_invalid(monkeypatch):
    monkeypatch.setenv("NIKKI_PERFORMANCE_PROFILE", "low")
    monkeypatch.setenv("NIKKI_ROUTER_NUM_CTX", "1024")
    assert rr.context_tokens() == 1024
    monkeypatch.setenv("NIKKI_ROUTER_NUM_CTX", "12288")
    assert rr.context_tokens() == 12288
    for bad in ("1023", "0", "-2048", "invalid", ""):
        monkeypatch.setenv("NIKKI_ROUTER_NUM_CTX", bad)
        assert rr.context_tokens() == 6144


def test_ollama_chat_sends_explicit_num_ctx_and_num_predict(monkeypatch):
    monkeypatch.setenv("NIKKI_ROUTER_NUM_CTX", "6144")
    captured = {}

    class _Resp:
        def raise_for_status(self):
            pass

        def json(self):
            return {"message": {"content": "CHAT"}, "prompt_eval_count": 500}

    def _fake_post(url, json=None, timeout=None):
        captured["url"] = url
        captured["json"] = json
        captured["timeout"] = timeout
        return _Resp()

    events = []
    monkeypatch.setattr(rr.requests, "post", _fake_post)
    monkeypatch.setattr(rr.debug_log, "log", lambda category, **fields: events.append((category, fields)))

    out = rr._ollama_chat("fake-model", [{"role": "user", "content": "hi"}], [], 4.5)
    assert out == {"content": "CHAT"}
    assert captured["url"].endswith("/api/chat")
    assert captured["timeout"] == 4.5
    assert captured["json"]["options"] == {"temperature": 0, "num_predict": 120, "num_ctx": 6144}
    assert events == []


def test_ollama_chat_logs_prompt_token_warnings_from_response(monkeypatch):
    monkeypatch.setenv("NIKKI_ROUTER_NUM_CTX", "4096")
    events = []
    monkeypatch.setattr(rr.debug_log, "log", lambda category, **fields: events.append((category, fields)))

    for count, expected_status in ((3500, "near_limit"), (4000, "overflow")):
        class _Resp:
            def __init__(self, eval_count):
                self._eval_count = eval_count

            def raise_for_status(self):
                pass

            def json(self):
                return {"message": {"content": "CHAT"}, "prompt_eval_count": self._eval_count}

        monkeypatch.setattr(rr.requests, "post", lambda *a, _c=count, **k: _Resp(_c))
        assert rr._ollama_chat("fake-model", [{"role": "user", "content": "hi"}], [], 2.0) == {"content": "CHAT"}
        assert events[-1] == (
            "ai_router",
            {
                "action": "context_budget",
                "status": expected_status,
                "model": "fake-model",
                "num_ctx": 4096,
                "prompt_tokens": count,
                "num_predict": 120,
            },
        )


def test_messages_keeps_history_when_it_fits_and_trims_oldest_at_tight_budget(monkeypatch):
    events = []
    monkeypatch.setattr(rr.debug_log, "log", lambda category, **fields: events.append((category, fields)))
    hist = [
        {"role": "user", "content": "turn zero oldest " + ("a" * 160)},
        {"role": "assistant", "content": "turn one reply " + ("b" * 160)},
        {"role": "user", "content": "turn two recent " + ("c" * 160)},
        {"role": "assistant", "content": "turn three newest " + ("d" * 160)},
    ]
    text = "play it again"
    full_msgs = rr._messages(text, hist, max_ctx=16384, tools=[])
    assert "turn zero oldest" in full_msgs[1]["content"]
    assert "turn three newest" in full_msgs[1]["content"]
    assert events == []

    # Size max_ctx so the full 4-turn prompt exceeds budget but 1-2 newest turns still fit.
    full_tokens = rr._estimate_tokens(full_msgs)
    overhead = rr._NUM_PREDICT + rr._BUDGET_MARGIN_TOKENS
    tight_ctx = full_tokens + overhead - 20
    trimmed_msgs = rr._messages(text, hist, max_ctx=tight_ctx, tools=[])
    assert trimmed_msgs[0]["content"] == rr.SYSTEM_PROMPT
    assert trimmed_msgs[1]["content"].endswith(f"New message, decide only about this: {text}")
    assert "turn zero oldest" not in trimmed_msgs[1]["content"]
    assert "turn three newest" in trimmed_msgs[1]["content"]
    assert len(events) == 1
    category, fields = events[0]
    assert category == "ai_router"
    assert fields["action"] == "context_budget"
    assert fields["status"] == "trimmed_history"
    assert fields["trimmed"] >= 1
    assert fields["num_ctx"] == tight_ctx
    assert fields["est_tokens"] <= tight_ctx


def test_messages_logs_est_overflow_without_dropping_user_message(monkeypatch):
    events = []
    monkeypatch.setattr(rr.debug_log, "log", lambda category, **fields: events.append((category, fields)))
    huge_tools = [{"type": "function", "function": {"name": "big", "description": "x" * 16000}}]
    msgs = rr._messages("how much battery is left", None, max_ctx=4096, tools=huge_tools)
    assert msgs[0]["content"] == rr.SYSTEM_PROMPT
    assert msgs[1]["content"] == "how much battery is left"
    assert len(events) == 1
    category, fields = events[0]
    assert category == "ai_router"
    assert fields["action"] == "context_budget"
    assert fields["status"] == "est_overflow"
    assert fields["num_ctx"] == 4096
    assert fields["est_tokens"] > 4096


def test_note_prompt_tokens_thresholds_and_invalid_values(monkeypatch):
    events = []
    monkeypatch.setattr(rr.debug_log, "log", lambda category, **fields: events.append((category, fields)))

    # num_ctx=4096, num_predict=120 -> warn at projected >= int(4096 * 0.85) == 3481 -> prompt >= 3361
    # overflow at projected > 4096 -> prompt >= 3977
    for data in (
        {},
        {"prompt_eval_count": 0},
        {"prompt_eval_count": -10},
        {"prompt_eval_count": "3500"},
        {"prompt_eval_count": 3360},
    ):
        rr._note_prompt_tokens("m", data, 4096)
    assert events == []

    rr._note_prompt_tokens("m", {"prompt_eval_count": 3361}, 4096)
    rr._note_prompt_tokens("m", {"prompt_eval_count": 3976}, 4096)
    rr._note_prompt_tokens("m", {"prompt_eval_count": 3977}, 4096)
    assert [fields["status"] for _cat, fields in events] == ["near_limit", "near_limit", "overflow"]
    assert [fields["prompt_tokens"] for _cat, fields in events] == [3361, 3976, 3977]

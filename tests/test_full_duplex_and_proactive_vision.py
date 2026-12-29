"""Seeing your screen: on request she looks at the window you're working in
(never her own, never the whole desktop when that window can be found) and
answers with the conversation in mind; the unprompted monitor is opt-in and
speaks only through the ambient arbiter."""
from types import SimpleNamespace

import pytest
from PIL import Image

from nikki.ai import llm
from nikki.ai.conversation import ConversationContext
from nikki.automation import commands
from nikki.core.intents import REGISTRY
from nikki.interaction import tts
from nikki.perception import proactive_vision as pv
from nikki.perception import win32_windows
from nikki.ui.ui_reactions import ReactionsMixin

JPEG = b"\xff\xd8\xff\xe0fake"


@pytest.fixture
def cloud(monkeypatch):
    monkeypatch.setenv("NIKKI_LLM_API_KEY", "test-key")
    monkeypatch.setenv("NIKKI_LLM_BASE_URL", "https://example.test/v1")
    monkeypatch.setenv("NIKKI_LLM_MODEL", "text-model")
    monkeypatch.delenv("NIKKI_VISION_MODEL", raising=False)
    sent = []

    def fake_at(endpoint, payload, timeout, action):
        sent.append((endpoint.model, payload))
        return fake_at.reply(endpoint.model)

    fake_at.reply = lambda model: {"content": "That's a missing import on line 3."}
    monkeypatch.setattr(llm, "_complete_message_at", fake_at)
    return SimpleNamespace(sent=sent, fake=fake_at)


def test_the_picture_and_question_go_to_the_cloud_model(cloud):
    history = [{"role": "user", "content": f"turn {i}"} for i in range(10)]
    answer = llm.query_vision(JPEG, prompt="what is this error?", history=history)
    assert answer == "That's a missing import on line 3."
    model, payload = cloud.sent[0]
    assert model == "text-model"
    messages = payload["messages"]
    assert messages[0]["role"] == "system" and "Never read code" in messages[0]["content"]
    assert [m["content"] for m in messages[1:-1]] == [f"turn {i}" for i in range(4, 10)]
    text, image = messages[-1]["content"]
    assert text == {"type": "text", "text": "what is this error?"}
    assert image["image_url"]["url"].startswith("data:image/jpeg;base64,")


def test_a_vision_model_can_be_named_and_the_next_one_takes_over(cloud, monkeypatch):
    monkeypatch.setenv("NIKKI_VISION_MODEL", "eyes-a, eyes-b")
    cloud.fake.reply = lambda model: None if model == "eyes-a" else {"content": "I see a red underline."}
    assert llm.query_vision(JPEG, prompt="look") == "I see a red underline."
    assert [m for m, _ in cloud.sent] == ["eyes-a", "eyes-b"]


def test_no_key_no_picture_sent(monkeypatch):
    monkeypatch.delenv("NIKKI_LLM_API_KEY", raising=False)
    called = []
    monkeypatch.setattr(llm, "_complete_message_at", lambda *a: called.append(a))
    assert llm.query_vision(JPEG, prompt="look") is None
    assert called == []


def _windows(monkeypatch, rects):
    infos = [
        win32_windows.WindowInfo(i, f"Work {i}", "code.exe", 9999, "Chrome_WidgetWin_1", False)
        for i in range(len(rects))
    ]
    monkeypatch.setattr(win32_windows, "list_windows", lambda include_minimized=True, **kw: infos)
    monkeypatch.setattr(win32_windows, "visible_rect", lambda hwnd: rects[hwnd])
    monkeypatch.setattr(win32_windows, "_cloaked", lambda hwnd: False)


def test_only_the_window_you_are_working_in_is_captured(monkeypatch):
    _windows(monkeypatch, [(0, 0, 120, 60), (100, 50, 1700, 1000)])
    grabbed = {}

    def grab(bbox=None, all_screens=False):
        grabbed.update(bbox=bbox, all_screens=all_screens)
        return Image.new("RGB", (1600, 950), "white")

    monkeypatch.setattr(pv.ImageGrab, "grab", grab)
    jpeg = pv.capture_screen_jpeg()
    assert jpeg[:2] == b"\xff\xd8"
    assert grabbed == {"bbox": (100, 50, 1700, 1000), "all_screens": True}


def test_without_a_window_it_falls_back_to_the_screen(monkeypatch):
    from nikki.agent import window_guard

    _windows(monkeypatch, [])
    monkeypatch.setattr(window_guard, "inspect_foreground", lambda block_private=True: window_guard.SensitiveStatus(sensitive=False, blocked=False))
    grabbed = []
    monkeypatch.setattr(pv.ImageGrab, "grab", lambda bbox=None, all_screens=False: grabbed.append(bbox) or Image.new("RGB", (10, 10)))
    assert pv.capture_screen_jpeg() == b""
    assert grabbed == []


def test_a_failed_capture_is_empty_not_an_error(monkeypatch):
    _windows(monkeypatch, [])

    def boom(**_k):
        raise OSError("no display")

    monkeypatch.setattr(pv.ImageGrab, "grab", boom)
    assert pv.capture_screen_jpeg() == b""


def test_big_screens_are_shrunk_but_stay_readable():
    image = Image.new("RGB", (3840, 2160), "white")
    shrunk = Image.open(__import__("io").BytesIO(pv._jpeg(image)))
    assert max(shrunk.size) == 1280


@pytest.mark.parametrize("phrase", [
    "look at my screen", "Nikki, what is this error?", "help me with this code", "can you see this",
    "what's on my screen", "whats wrong with my code", "explain this traceback", "check the window",
])
def test_screen_phrases(phrase):
    assert REGISTRY.get("VISION_ANALYZE_SCREEN").matcher(phrase)


@pytest.mark.parametrize("phrase", [
    "look at the weather", "check my email", "what do you see", "open the screen recorder", "take a screenshot",
])
def test_not_screen_phrases(phrase):
    assert not REGISTRY.get("VISION_ANALYZE_SCREEN").matcher(phrase)


def test_she_looks_then_answers_with_the_conversation_in_mind(monkeypatch):
    order, said = [], []
    conv = ConversationContext()
    conv.add_user("my build keeps failing")
    conv.add_spoken("Oh no, which step?")
    conv.add_user("what is this error?")
    state = SimpleNamespace(conversation=conv)
    monkeypatch.setattr(llm, "available", lambda: True)
    monkeypatch.setattr(pv, "capture_screen_jpeg", lambda: order.append("capture") or JPEG)

    def analyze(question, history=None, jpeg=None, timeout=20.0):
        order.append(("analyze", question, jpeg, [m["content"] for m in history]))
        return "The test can't find the config file."

    monkeypatch.setattr(pv, "analyze_screen", analyze)
    monkeypatch.setattr(tts, "say", lambda text, record_as=None, **k: order.append(("say", text, record_as)))
    monkeypatch.setattr(commands, "_say", lambda st, text, *a, **k: said.append(text))
    REGISTRY.get("VISION_ANALYZE_SCREEN").handler(state, "what is this error?")
    assert order[0] == "capture"
    says = [o for o in order if isinstance(o, tuple) and o[0] == "say"]
    assert says and says[0][2] == ""
    analyzed = [o for o in order if isinstance(o, tuple) and o[0] == "analyze"][0]
    assert analyzed[1:3] == ("what is this error?", JPEG)
    assert analyzed[3] == ["my build keeps failing", "Oh no, which step?"]
    assert said == ["The test can't find the config file."]


def test_without_the_ai_she_says_why_she_cannot_look(monkeypatch):
    said, captured = [], []
    monkeypatch.setattr(llm, "available", lambda: False)
    monkeypatch.setattr(pv, "capture_screen_jpeg", lambda: captured.append(1) or JPEG)
    monkeypatch.setattr(commands, "_say", lambda st, text, *a, **k: said.append(text))
    REGISTRY.get("VISION_ANALYZE_SCREEN").handler(SimpleNamespace(conversation=None), "look at my screen")
    assert captured == []
    assert "AI brain" in said[0]


def test_a_model_that_cannot_see_gets_an_honest_answer(monkeypatch):
    said = []
    monkeypatch.setattr(llm, "available", lambda: True)
    monkeypatch.setattr(pv, "capture_screen_jpeg", lambda: JPEG)
    monkeypatch.setattr(pv, "analyze_screen", lambda *a, **k: None)
    monkeypatch.setattr(tts, "say", lambda *a, **k: None)
    monkeypatch.setattr(commands, "_say", lambda st, text, *a, **k: said.append(text))
    REGISTRY.get("VISION_ANALYZE_SCREEN").handler(SimpleNamespace(conversation=None), "look at my screen")
    assert "couldn't make sense of it" in said[0]


def test_the_unprompted_monitor_is_off_unless_asked_for(monkeypatch):
    monkeypatch.delenv("NIKKI_PROACTIVE_VISION", raising=False)
    monitor = pv.ProactiveVisionMonitor(bus=None)
    monitor.start()
    assert monitor._thread is None
    monkeypatch.setenv("NIKKI_PROACTIVE_VISION", "true")
    assert pv.enabled()


def _monitor(monkeypatch, remark="Your build just failed on the lint step."):
    published = []
    bus = SimpleNamespace(publish=lambda name, **p: published.append((name, p)))
    images = {"img": Image.new("RGB", (64, 64), "white")}
    monkeypatch.setattr(pv, "_grab", lambda: images["img"])
    monkeypatch.setattr(llm, "available", lambda: True)
    monkeypatch.setattr(llm, "vision_available", lambda: True)
    asked = []
    monkeypatch.setattr(llm, "query_vision", lambda jpeg, prompt, **k: asked.append(prompt) or remark)
    return pv.ProactiveVisionMonitor(bus, cooldown_s=300.0), published, asked, images


def test_a_changed_screen_with_something_to_say_is_published(monkeypatch):
    monitor, published, asked, _ = _monitor(monkeypatch)
    assert monitor.check_once(now=1000.0) == "Your build just failed on the lint step."
    assert published == [("proactive_vision_insight", {"text": "Your build just failed on the lint step."})]


def test_it_keeps_quiet_on_no_action_unchanged_screens_and_during_the_cooldown(monkeypatch):
    monitor, published, asked, images = _monitor(monkeypatch, remark="NO_ACTION")
    assert monitor.check_once(now=1000.0) is None
    assert monitor.check_once(now=1020.0) is None
    assert len(asked) == 1
    monitor, published, asked, images = _monitor(monkeypatch)
    monitor.check_once(now=1000.0)
    images["img"] = Image.linear_gradient("L").convert("RGB")
    assert monitor.check_once(now=1100.0) is None
    assert len(published) == 1


def test_its_remarks_go_through_the_ambient_arbiter():
    calls = []
    pet = SimpleNamespace(
        _queue_ambient_cause=lambda source, cause: calls.append(("cause", source)),
        _say_ambient=lambda text, mood=None: calls.append(("ambient", text, mood)),
    )
    ReactionsMixin._on_vision_insight(pet, text="Looks like a merge conflict.")
    assert calls == [("cause", "vision"), ("ambient", "Looks like a merge conflict.", "curious")]


def test_proactive_monitor_falls_back_to_local_ocr_and_text_llm(monkeypatch):
    from nikki.perception import ocr

    published = []
    bus = SimpleNamespace(publish=lambda name, **p: published.append((name, p)))
    monkeypatch.setattr(pv, "_grab", lambda: Image.new("RGB", (64, 64), "white"))
    monkeypatch.setattr(llm, "vision_available", lambda: False)
    monkeypatch.setattr(llm, "available", lambda: True)
    monkeypatch.setattr(
        llm,
        "query_vision",
        lambda *a, **k: (_ for _ in ()).throw(AssertionError("query_vision must not run when vision_available is False")),
    )
    monkeypatch.setattr(ocr, "available", lambda: True)
    monkeypatch.setattr(ocr, "ocr_image", lambda img, max_chars=1200: "TypeError: cannot read properties of undefined")

    chat_calls = []

    def fake_chat(messages, **kwargs):
        chat_calls.append(messages)
        return "Looks like a TypeError in your app."

    monkeypatch.setattr(llm, "chat", fake_chat)

    monitor = pv.ProactiveVisionMonitor(bus, cooldown_s=300.0)
    remark = monitor.check_once(now=1000.0)
    assert remark == "Looks like a TypeError in your app."
    assert len(chat_calls) == 1
    assert "TypeError: cannot read properties of undefined" in chat_calls[0][-1]["content"]
    assert published == [("proactive_vision_insight", {"text": "Looks like a TypeError in your app."})]


def test_proactive_monitor_falls_back_when_loopback_vision_returns_none(monkeypatch):
    from nikki.perception import ocr

    published = []
    bus = SimpleNamespace(publish=lambda name, **p: published.append((name, p)))
    monkeypatch.setattr(pv, "_grab", lambda: Image.new("RGB", (64, 64), "white"))
    # Loopback Ollama can make vision_available() True even when the active model is text-only and query_vision() returns None
    monkeypatch.setattr(llm, "vision_available", lambda: True)
    monkeypatch.setattr(llm, "available", lambda: True)
    monkeypatch.setattr(llm, "query_vision", lambda *a, **k: None)
    monkeypatch.setattr(ocr, "available", lambda: True)
    monkeypatch.setattr(ocr, "ocr_image", lambda img, max_chars=1200: "SyntaxError: invalid syntax")
    monkeypatch.setattr(llm, "chat", lambda messages, **k: "There's a SyntaxError on screen.")

    monitor = pv.ProactiveVisionMonitor(bus, cooldown_s=300.0)
    assert monitor.check_once(now=1000.0) == "There's a SyntaxError on screen."
    assert published == [("proactive_vision_insight", {"text": "There's a SyntaxError on screen."})]


def test_proactive_monitor_quiet_when_no_ocr_text_and_no_vision(monkeypatch):
    from nikki.perception import ocr

    monkeypatch.setattr(pv, "_grab", lambda: Image.new("RGB", (64, 64), "white"))
    monkeypatch.setattr(llm, "vision_available", lambda: False)
    monkeypatch.setattr(llm, "available", lambda: True)
    monkeypatch.setattr(ocr, "available", lambda: False)
    chat_calls = []
    monkeypatch.setattr(llm, "chat", lambda *a, **k: chat_calls.append(1) or "should not run")

    monitor = pv.ProactiveVisionMonitor(bus=None, cooldown_s=300.0)
    assert monitor.check_once(now=1000.0) is None
    assert chat_calls == []

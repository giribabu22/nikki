"""Tests for nikki/ai/local_llm_server.py -- the on-device brain's
OpenAI-style server. No model is loaded: the pure translation parts are
tested directly, and the HTTP layer runs for real against a fake Brain
whose generate() replays scripted output. Requests go through http.client:
conftest blocks the requests library so nothing reaches a real server, and
this one is in-process."""
import http.client
import json
import threading

import pytest

from nikki.ai import local_llm_server as srv


# -- message translation --------------------------------------------------------


def test_text_messages_pass_through():
    out = srv.translate_messages([
        {"role": "system", "content": "be nikki"},
        {"role": "user", "content": [{"type": "text", "text": "hi "}, {"type": "text", "text": "there"}]},
    ])
    assert out == [{"role": "system", "content": "be nikki"}, {"role": "user", "content": "hi there"}]


def test_tool_round_trip_resolves_names_and_merges_results():
    out = srv.translate_messages([
        {"role": "user", "content": "weather and reminder"},
        {"role": "assistant", "content": None, "tool_calls": [
            {"id": "a", "type": "function", "function": {"name": "get_weather", "arguments": '{"city": "Pune"}'}},
            {"id": "b", "type": "function", "function": {"name": "set_reminder", "arguments": "not json"}},
        ]},
        {"role": "tool", "tool_call_id": "a", "content": '{"ok": true}'},
        {"role": "tool", "tool_call_id": "b", "content": '{"ok": false}'},
    ])
    assert out[1] == {"role": "assistant", "content": "", "tool_calls": [
        {"type": "function", "function": {"name": "get_weather", "arguments": {"city": "Pune"}}},
        {"type": "function", "function": {"name": "set_reminder", "arguments": {}}},
    ]}
    assert out[2] == {"role": "tool", "content": [
        {"type": "tool_response", "name": "get_weather", "response": '{"ok": true}'},
        {"type": "tool_response", "name": "set_reminder", "response": '{"ok": false}'},
    ]}


@pytest.mark.parametrize("messages", [
    [],
    None,
    [{"role": "tool", "tool_call_id": "unknown", "content": "x"}],
    [{"role": "user", "content": "hi"}, {"role": "assistant", "content": "hello"}],
    [{"role": "narrator", "content": "x"}],
    [{"role": "user", "content": 42}],
])
def test_malformed_messages_raise(messages):
    with pytest.raises(ValueError):
        srv.translate_messages(messages)


# -- sampling and limits ---------------------------------------------------------


def test_sampling_defaults_turn_sampling_on_with_a_fresh_seed():
    a, b = srv.sampling_for({}), srv.sampling_for({})
    # top_k is what switches the runtime off greedy decoding.
    assert a["top_k"] == srv._DEFAULT_TOP_K and a["top_p"] == srv._DEFAULT_TOP_P
    assert a["temperature"] == srv._DEFAULT_TEMPERATURE
    assert a["seed"] != b["seed"]


def test_sampling_keeps_what_the_request_set():
    assert srv.sampling_for({"temperature": 0.2, "top_k": 5, "top_p": 0.5, "seed": 7}) == {
        "temperature": 0.2, "top_k": 5, "top_p": 0.5, "seed": 7}


def test_max_tokens_reads_either_name():
    assert srv.max_tokens_for({"max_tokens": 60}) == 60
    assert srv.max_tokens_for({"max_completion_tokens": 30, "max_tokens": 60}) == 30
    assert srv.max_tokens_for({}) is None
    for bad in (0, -1, "60", True, 1.5):
        with pytest.raises(ValueError):
            srv.max_tokens_for({"max_tokens": bad})


def test_resolve_model_accepts_a_path_or_an_imported_id(tmp_path):
    path = tmp_path / "custom.litertlm"
    assert srv.resolve_model(str(path)) == path
    assert srv.resolve_model("gemma4-e2b") == srv.MODELS_DIR / "gemma4-e2b" / "model.litertlm"


# -- the HTTP layer, against a fake brain ----------------------------------------


class FakeBrain:
    model_id = "fake-model"

    def __init__(self, script, ready=True, error=None):
        self.script = script
        self.error = error
        self.ready = threading.Event()
        if ready:
            self.ready.set()
        self.calls = []
        self.closed_early = False

    def generate(self, messages, tools, sampling, max_tokens):
        self.calls.append({"messages": messages, "tools": tools, "sampling": sampling, "max_tokens": max_tokens})
        finished = False
        try:
            for event in self.script:
                if isinstance(event, Exception):
                    raise event
                yield event
            finished = True
        finally:
            self.closed_early = not finished


class Client:
    def __init__(self, port):
        self.port = port

    def _send(self, method, path, body=None, headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        payload = json.dumps(body).encode() if body is not None else None
        conn.request(method, "/v1" + path, body=payload,
                     headers={"Content-Type": "application/json", **(headers or {})})
        resp = conn.getresponse()
        data = resp.read()
        conn.close()
        return resp.status, data

    def get(self, path):
        status, data = self._send("GET", path)
        return status, json.loads(data)

    def post(self, body):
        status, data = self._send("POST", "/chat/completions", body)
        return status, json.loads(data)

    def stream(self, body):
        """The SSE `data:` payloads, in order."""
        status, data = self._send("POST", "/chat/completions", dict(body, stream=True))
        assert status == 200
        return [line[6:] for line in data.decode().splitlines() if line.startswith("data: ")]


@pytest.fixture
def serve():
    servers = []

    def start(brain):
        server = srv._Server(("127.0.0.1", 0), brain, verbose=False)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        servers.append(server)
        return Client(server.server_address[1])

    yield start
    for server in servers:
        server.shutdown()
        server.server_close()


HI = [{"role": "user", "content": "hi"}]


def test_health_reports_loading_ready_and_failed(serve):
    assert serve(FakeBrain([], ready=False)).get("/models")[0] == 503
    assert serve(FakeBrain([], ready=False, error="boom")).get("/models")[0] == 500
    status, body = serve(FakeBrain([])).get("/models")
    assert status == 200 and body["data"][0]["id"] == "fake-model"


@pytest.mark.parametrize("headers", [
    {"Origin": "https://evil.example"},
    {"Origin": "null"},
    {"Host": "evil.example"},
    {"Host": "evil.example:9379"},
])
def test_browser_and_rebinding_requests_are_refused_before_the_engine(serve, headers):
    brain = FakeBrain([("text", "secret")])
    client = serve(brain)
    assert client._send("GET", "/models", headers=headers)[0] == 403
    assert client._send("POST", "/chat/completions", {"messages": HI}, headers=headers)[0] == 403
    assert brain.calls == [] if hasattr(brain, "calls") else True


@pytest.mark.parametrize("host", ["127.0.0.1:9379", "localhost:9379", "[::1]:9379"])
def test_loopback_hosts_are_served(serve, host):
    assert serve(FakeBrain([])).get("/models")[0] == 200
    client = serve(FakeBrain([]))
    assert client._send("GET", "/models", headers={"Host": host})[0] == 200


def test_completion_while_loading_is_503(serve):
    assert serve(FakeBrain([], ready=False)).post({"messages": HI})[0] == 503


def test_plain_completion(serve):
    brain = FakeBrain([("text", "Hey "), ("text", "Giri!")])
    status, body = serve(brain).post({"model": "anything", "messages": HI, "max_tokens": 60, "temperature": 0.3})
    assert status == 200
    assert body["choices"][0] == {
        "index": 0, "message": {"role": "assistant", "content": "Hey Giri!"}, "finish_reason": "stop"}
    call = brain.calls[0]
    assert call["max_tokens"] == 60 and call["sampling"]["temperature"] == 0.3
    assert call["tools"] == []


def test_tool_call_completion_matches_what_the_planner_reads(serve):
    brain = FakeBrain([("tool_call", ("get_weather", {"city": "Pune"}))])
    tool = {"type": "function", "function": {"name": "get_weather", "parameters": {"type": "object"}}}
    _, body = serve(brain).post({"messages": [{"role": "user", "content": "weather?"}], "tools": [tool]})
    choice = body["choices"][0]
    assert choice["finish_reason"] == "tool_calls"
    (call,) = choice["message"]["tool_calls"]
    assert call["function"]["name"] == "get_weather"
    assert json.loads(call["function"]["arguments"]) == {"city": "Pune"}
    assert call["id"].startswith("call_")
    assert brain.calls[0]["tools"] == [tool]


def test_stream_is_what_llm_chat_stream_parses(serve):
    events = serve(FakeBrain([("text", '{"emotion": "happy", '), ("text", '"speech": "Hi!"}')])).stream(
        {"messages": HI})
    assert events[-1] == "[DONE]"
    chunks = [json.loads(e) for e in events[:-1]]
    text = "".join(c["choices"][0]["delta"].get("content", "") for c in chunks)
    assert text == '{"emotion": "happy", "speech": "Hi!"}'
    assert chunks[-1]["choices"][0]["finish_reason"] == "stop"


def test_streamed_tool_calls_come_before_the_finish(serve):
    events = serve(FakeBrain([("tool_call", ("open_app", {"app_name": "spotify"}))])).stream({"messages": HI})
    chunks = [json.loads(e) for e in events[:-1]]
    (call,) = chunks[-2]["choices"][0]["delta"]["tool_calls"]
    assert call["index"] == 0 and call["function"]["name"] == "open_app"
    assert chunks[-1]["choices"][0]["finish_reason"] == "tool_calls"


def test_bad_request_is_400_and_never_reaches_the_engine(serve):
    brain = FakeBrain([("text", "x")])
    assert serve(brain).post({"messages": HI, "max_tokens": "lots"})[0] == 400
    assert brain.calls == []


def test_failed_generation_is_500_and_the_server_keeps_serving(serve):
    brain = FakeBrain([RuntimeError("gpu fell over")])
    client = serve(brain)
    assert client.post({"messages": HI})[0] == 500
    brain.script = [("text", "still here")]
    assert client.post({"messages": HI})[1]["choices"][0]["message"]["content"] == "still here"


def test_failed_generation_mid_stream_ends_the_stream_with_an_error(serve):
    events = serve(FakeBrain([("text", "Hel"), RuntimeError("gpu fell over")])).stream({"messages": HI})
    assert events[-1] == "[DONE]"
    assert "error" in json.loads(events[-2])

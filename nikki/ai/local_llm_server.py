"""Nikki's on-device brain: an OpenAI-style /v1/chat/completions server over
LiteRT-LM (a Gemma model on this machine's GPU), so llm.py talks to it
exactly the way it talks to the cloud -- same chat, tool-calling and
streaming shapes, no second code path.

Run as its own process (local_brain.py starts and stops it):

    python -m nikki.ai.local_llm_server --model gemma4-e2b --backend gpu

A separate process so a native crash in the GPU runtime can't take the pet
down with it, and so the multi-GB model isn't resident in Nikki's own
process.

Why not `litert-lm serve`, which speaks the same protocol? Measured on an
RTX 4060 with Gemma 4 E2B, three things made it wrong for a voice:

- it turns on constrained decoding for every new conversation, which costs
  ~1.6 s before the first token (0.12 s without). Nikki's system prompt
  carries live context, so nearly every request is a new conversation.
  Here it's never on.
- it decodes greedily unless the request carries top_k *and* a seed, so
  the same line always got the same reply. The cloud API rejects top_k, so
  llm.py can't send it; here sampling defaults are filled in server-side.
- it ignores max_tokens (it reads only max_completion_tokens), so reply
  length caps had no effect. Both are honoured here.

Only what Nikki sends is supported: text content, assistant tool calls and
tool results. No images, audio or response_format.
"""
from __future__ import annotations

import argparse
import json
import random
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from nikki.core import resources

DEFAULT_PORT = 9379
MODELS_DIR = Path.home() / ".litert-lm" / "models"
# Sampling defaults for requests that don't say otherwise. top_k is what
# switches the runtime from greedy decoding to sampling at all.
_DEFAULT_TOP_K = 40
_DEFAULT_TOP_P = 0.95
_DEFAULT_TEMPERATURE = 0.8
# The context window the engine allocates for. Half on a low-memory machine
# (core/resources.py): the KV cache scales with it, and spoken replies plus a
# few turns of history fit in 2048 with room to spare.
_MAX_NUM_TOKENS = resources.pick(low=2048, balanced=4096)


def resolve_model(ref: str) -> Path:
    """A .litertlm path, or the id of a model imported with
    `litert-lm import` (~/.litert-lm/models/<id>/model.litertlm)."""
    path = Path(ref).expanduser()
    if path.suffix == ".litertlm":
        return path
    return MODELS_DIR / ref / "model.litertlm"


def _text_of(content: Any) -> str:
    """OpenAI content is a string or a list of parts; only text parts are
    kept."""
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(p.get("text", "") for p in content if isinstance(p, dict) and p.get("type") == "text")
    raise ValueError("content must be a string or a list of parts")


def translate_messages(messages: Any) -> list[dict]:
    """OpenAI chat messages -> LiteRT-LM conversation messages. A tool
    result names its tool by the id of the call it answers, so ids are
    resolved against the assistant tool calls earlier in the list.
    Consecutive tool results merge into one tool turn, as LiteRT-LM
    expects. Raises ValueError on anything malformed."""
    if not isinstance(messages, list) or not messages:
        raise ValueError("messages must be a non-empty list")
    name_by_call_id: dict[str, str] = {}
    out: list[dict] = []
    for msg in messages:
        if not isinstance(msg, dict):
            raise ValueError("each message must be an object")
        role = msg.get("role")
        if role in ("system", "user"):
            out.append({"role": role, "content": _text_of(msg.get("content"))})
        elif role == "assistant":
            calls = []
            for call in msg.get("tool_calls") or []:
                fn = call.get("function") or {}
                try:
                    args = json.loads(fn.get("arguments") or "{}")
                except ValueError:
                    args = {}
                if call.get("id") and fn.get("name"):
                    name_by_call_id[call["id"]] = fn["name"]
                calls.append({"type": "function", "function": {"name": fn.get("name"), "arguments": args}})
            entry: dict[str, Any] = {"role": "assistant", "content": _text_of(msg.get("content"))}
            if calls:
                entry["tool_calls"] = calls
            out.append(entry)
        elif role == "tool":
            name = name_by_call_id.get(msg.get("tool_call_id") or "")
            if name is None:
                raise ValueError(f"no tool call matches tool_call_id {msg.get('tool_call_id')!r}")
            part = {"type": "tool_response", "name": name, "response": _text_of(msg.get("content"))}
            if out and out[-1]["role"] == "tool":
                out[-1]["content"].append(part)
            else:
                out.append({"role": "tool", "content": [part]})
        else:
            raise ValueError(f"unsupported role {role!r}")
    if out[-1]["role"] not in ("user", "tool"):
        raise ValueError("the last message must be from the user or a tool")
    return out


def sampling_for(body: dict) -> dict:
    """SamplerConfig fields for a request: whatever it set, with sampling
    defaults and a fresh random seed for whatever it didn't."""
    seed = body.get("seed")
    return {
        "temperature": float(body.get("temperature", _DEFAULT_TEMPERATURE)),
        "top_k": int(body.get("top_k", _DEFAULT_TOP_K)),
        "top_p": float(body.get("top_p", _DEFAULT_TOP_P)),
        "seed": int(seed) if seed is not None else random.randrange(1 << 31),
    }


def max_tokens_for(body: dict) -> int | None:
    value = body.get("max_completion_tokens", body.get("max_tokens"))
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValueError("max_tokens must be a positive integer")
    return value


def openai_tool_calls(calls: list[tuple[str, dict]], stamp: str) -> list[dict]:
    """(name, arguments) pairs from the model -> OpenAI tool_calls, with
    ids unique to this response."""
    return [
        {"id": f"call_{stamp}_{i}", "type": "function", "function": {"name": name, "arguments": json.dumps(args)}}
        for i, (name, args) in enumerate(calls)
    ]


def completion_body(model: str, text: str, tool_calls: list[dict], stamp: str) -> dict:
    message: dict[str, Any] = {"role": "assistant", "content": text or None}
    if tool_calls:
        message["tool_calls"] = tool_calls
    return {
        "id": f"chatcmpl_{stamp}",
        "object": "chat.completion",
        "created": int(time.time()),
        "model": model,
        "choices": [{"index": 0, "message": message, "finish_reason": "tool_calls" if tool_calls else "stop"}],
    }


def chunk_body(model: str, stamp: str, delta: dict, finish_reason: str | None = None) -> dict:
    return {
        "id": f"chatcmpl_{stamp}",
        "object": "chat.completion.chunk",
        "created": int(time.time()),
        "model": model,
        "choices": [{"index": 0, "delta": delta, "finish_reason": finish_reason}],
    }


class Brain:
    """The loaded engine, and one generation at a time on it."""

    def __init__(self, model_path: Path, backend: str):
        self.model_path = model_path
        self.backend = backend
        self.model_id = model_path.parent.name if model_path.name == "model.litertlm" else model_path.stem
        self.engine = None
        self.error: str | None = None
        self.ready = threading.Event()
        self.lock = threading.Lock()

    def load(self) -> None:
        import litert_lm

        started = time.monotonic()
        try:
            backend = litert_lm.Backend.GPU() if self.backend == "gpu" else litert_lm.Backend.CPU()
            engine = litert_lm.Engine(str(self.model_path), backend=backend, max_num_tokens=_MAX_NUM_TOKENS,
                                      cache_dir="")
            engine.__enter__()
            # The first generation also compiles kernels -- pay that here,
            # not on the first thing the user says.
            with engine.create_conversation(automatic_tool_calling=False) as conv:
                for _ in conv.send_message_async("hi", max_output_tokens=1):
                    pass
        except Exception as exc:  # noqa: BLE001 -- any load failure is reported, not raised
            self.error = f"{type(exc).__name__}: {exc}"
            print(f"local brain: failed to load {self.model_path} ({self.error})", flush=True)
            return
        self.engine = engine
        self.ready.set()
        print(f"local brain: ready in {time.monotonic() - started:.1f}s ({self.model_id}, {self.backend})", flush=True)

    def generate(self, messages: list[dict], tools: list[dict], sampling: dict, max_tokens: int | None):
        """Yields ("text", str) and ("tool_call", (name, args)) as the model
        produces them. Holds the lock throughout: the engine runs one
        conversation at a time. Closing the generator early (the client
        went away) cancels the generation."""
        import litert_lm

        class _Declared(litert_lm.Tool):
            """A tool the model may call; Nikki runs it, never this process."""

            def __init__(self, definition: dict):
                self.definition = definition

            def get_tool_description(self) -> dict:
                return self.definition

            def execute(self, param):
                raise NotImplementedError

        with self.lock:
            conv = self.engine.create_conversation(
                messages=messages[:-1],
                tools=[_Declared(t) for t in tools] or None,
                automatic_tool_calling=False,
                sampler_config=litert_lm.SamplerConfig(**sampling),
            ).__enter__()
            finished = False
            try:
                for chunk in conv.send_message_async(messages[-1], max_output_tokens=max_tokens):
                    text = "".join(c.text for c in chunk.contents if isinstance(c, litert_lm.Content.Text))
                    if text:
                        yield "text", text
                    for call in chunk.tool_calls or []:
                        yield "tool_call", (call.name, dict(call.arguments))
                finished = True
            finally:
                if not finished:
                    conv.cancel_process()
                conv.__exit__(None, None, None)


class _Handler(BaseHTTPRequestHandler):
    server: "_Server"
    protocol_version = "HTTP/1.1"

    def log_message(self, format, *args):  # noqa: A002 -- the stdlib's name
        pass  # one line per request would drown the useful output

    def _json(self, status: int, payload: dict) -> None:
        data = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _error(self, status: int, message: str) -> None:
        self._json(status, {"error": {"message": message}})

    def _from_a_browser_or_foreign_host(self) -> bool:
        """The server is loopback-only but has no credentials, so any web page
        could still POST to it from the user's own browser. Browsers always
        attach `Origin` to cross-site requests and DNS rebinding arrives with
        a foreign `Host`; Nikki's own clients send neither."""
        if self.headers.get("Origin") is not None:
            return True
        host = (self.headers.get("Host") or "").rsplit(":", 1)[0].strip("[]").lower()
        return host not in ("", "127.0.0.1", "localhost", "::1")

    _DRAIN_CAP = 1 << 20

    def _refuse(self) -> None:
        # Read the body before answering: closing a socket with unread request
        # bytes makes Windows reset it, and the client then sees a connection
        # error instead of the 403. Capped so a huge body can't tie us up.
        try:
            length = min(int(self.headers.get("Content-Length") or 0), self._DRAIN_CAP)
        except ValueError:
            length = 0
        while length > 0:
            chunk = self.rfile.read(min(length, 65536))
            if not chunk:
                break
            length -= len(chunk)
        self.close_connection = True
        self._error(403, "forbidden")

    def do_GET(self) -> None:  # noqa: N802 -- the stdlib's name
        if self._from_a_browser_or_foreign_host():
            return self._refuse()
        brain = self.server.brain
        if self.path.rstrip("/") not in ("/v1/models", "/models"):
            return self._error(404, "not found")
        if brain.error:
            return self._error(500, brain.error)
        if not brain.ready.is_set():
            return self._error(503, "loading")
        self._json(200, {"object": "list", "data": [{"id": brain.model_id, "object": "model", "owned_by": "nikki"}]})

    def do_POST(self) -> None:  # noqa: N802 -- the stdlib's name
        if self._from_a_browser_or_foreign_host():
            return self._refuse()
        brain = self.server.brain
        if self.path.rstrip("/") not in ("/v1/chat/completions", "/chat/completions"):
            return self._error(404, "not found")
        if not brain.ready.is_set():
            return self._error(503, brain.error or "loading")
        try:
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
            messages = translate_messages(body.get("messages"))
            tools = [t for t in body.get("tools") or [] if t.get("type") == "function"]
            sampling = sampling_for(body)
            max_tokens = max_tokens_for(body)
        except (ValueError, TypeError, AttributeError) as exc:
            return self._error(400, str(exc))

        stamp = f"{time.time_ns()}"
        started = time.monotonic()
        events = brain.generate(messages, tools, sampling, max_tokens)
        try:
            if body.get("stream"):
                self._stream(events, stamp)
            else:
                text, calls = [], []
                for kind, value in events:
                    (text if kind == "text" else calls).append(value)
                self._json(200, completion_body(brain.model_id, "".join(text), openai_tool_calls(calls, stamp), stamp))
        except ConnectionError:
            # The caller gave up (an interrupted reply); generate() cancels on
            # close. Windows reports it as ConnectionAbortedError, others as
            # BrokenPipe/ConnectionReset -- all ConnectionError.
            pass
        except Exception as exc:  # noqa: BLE001 -- a failed generation is a 500, not a dead server
            print(f"local brain: generation failed ({type(exc).__name__}: {exc})", flush=True)
            try:
                self._error(500, f"{type(exc).__name__}: {exc}")
            except OSError:
                pass
        finally:
            events.close()
        if self.server.verbose:
            print(f"local brain: {'stream' if body.get('stream') else 'reply'} in {time.monotonic() - started:.2f}s",
                  flush=True)

    def _stream(self, events, stamp: str) -> None:
        model = self.server.brain.model_id
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "close")
        self.end_headers()
        self.close_connection = True

        def send(payload: dict | str) -> None:
            data = payload if isinstance(payload, str) else json.dumps(payload)
            self.wfile.write(f"data: {data}\n\n".encode("utf-8"))
            self.wfile.flush()

        send(chunk_body(model, stamp, {"role": "assistant"}))
        calls = []
        try:
            for kind, value in events:
                if kind == "text":
                    send(chunk_body(model, stamp, {"content": value}))
                else:
                    calls.append(value)
        except ConnectionError:
            raise
        except Exception as exc:  # noqa: BLE001 -- headers are out; report in-stream and end it
            print(f"local brain: generation failed mid-stream ({type(exc).__name__}: {exc})", flush=True)
            send({"error": {"message": f"{type(exc).__name__}: {exc}"}})
            send("[DONE]")
            return
        if calls:
            tool_calls = [dict(call, index=i) for i, call in enumerate(openai_tool_calls(calls, stamp))]
            send(chunk_body(model, stamp, {"tool_calls": tool_calls}))
        send(chunk_body(model, stamp, {}, "tool_calls" if calls else "stop"))
        send("[DONE]")


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    # On Windows SO_REUSEADDR lets a second server bind a port that's already
    # serving, and requests then land on either one. A port in use should be
    # an error instead -- local_brain reuses a healthy server it finds there.
    allow_reuse_address = False

    def __init__(self, address, brain: Brain, verbose: bool):
        super().__init__(address, _Handler)
        self.brain = brain
        self.verbose = verbose


def _exit_with_parent(pid: int, server: _Server) -> None:
    """Stop serving once the process that started us is gone, so a crashed
    or killed Nikki doesn't leave a multi-GB model resident on the GPU."""
    import psutil

    try:
        parent = psutil.Process(pid)
        parent.wait()
    except psutil.Error:
        pass  # already gone
    print("local brain: Nikki exited, shutting down", flush=True)
    server.shutdown()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--model", required=True, help="a .litertlm path or an imported model id")
    parser.add_argument("--backend", choices=("gpu", "cpu"), default="gpu")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--parent-pid", type=int, help="exit when this process does")
    parser.add_argument("--verbose", action="store_true", help="log each request's duration")
    args = parser.parse_args(argv)

    model_path = resolve_model(args.model)
    if not model_path.exists():
        print(f"local brain: no model at {model_path} -- import one with `litert-lm import`", flush=True)
        return 2
    brain = Brain(model_path, args.backend)
    # Only ever this machine: there's no key, and the conversation is private.
    try:
        server = _Server(("127.0.0.1", args.port), brain, args.verbose)
    except OSError as exc:
        print(f"local brain: can't listen on 127.0.0.1:{args.port} ({exc})", flush=True)
        return 3
    print(f"local brain: loading {model_path} on {args.backend}, serving 127.0.0.1:{args.port}", flush=True)
    threading.Thread(target=brain.load, name="local-brain-load", daemon=True).start()
    if args.parent_pid:
        threading.Thread(target=_exit_with_parent, args=(args.parent_pid, server), daemon=True).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())

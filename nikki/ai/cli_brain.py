"""Conversation replies through an AI app the user is already signed in to:
Antigravity (agy), Claude (claude) or Codex (codex).

Runs the provider's own unmodified program in its headless mode, with its tools
switched off, in an empty folder. The conversation goes in on stdin, never on
the command line, and Nikki never reads the program's sign-in tokens. Only
conversation replies come here; tool calls and computer control do not.
"""
from __future__ import annotations

import atexit
import collections
import json
import os
import queue
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time

from nikki.ai import provider_auth
from nikki.ai.router import Endpoint
from nikki.core import debug_log

SCHEME = "cli://"
CHAT_PROVIDERS = ("antigravity", "claude", "codex")
PERSONAL_BUILD_ONLY = frozenset({"claude"})
CLI_DEFAULT_MODEL = "default"

COOLDOWN_S = 60.0
LIMIT_COOLDOWN_S = 600.0
SPARE_IDLE_S = 600.0
TEST_TIMEOUT_S = 45.0

_MODEL_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/\[\]-]{0,99}$")
_LIMIT_RE = re.compile(r"usage limit|rate limit|quota|credits|resource.?exhausted|too many requests", re.I)
_LOGIN_RE = re.compile(r"not (?:logged|signed) in|log ?in|sign ?in|unauthenticated|unauthori[sz]ed|expired", re.I)

_SYSTEM = (
    "You write the next spoken reply for Nikki, a desktop companion. Follow the text inside <instructions>, "
    "including its output format. Reply with that text only."
)
_NO_TOOLS = "Answer from the conversation alone: do not use tools, files, commands or the web."

_AGY_SETTINGS = json.dumps({
    "permissions": {
        "deny": ["command(*)", "read_file(*)", "write_file(*)", "read_url(*)", "execute_url(*)", "mcp(*)"],
    },
}, separators=(",", ":"))

_CODEX_OFF = (
    "shell_tool", "unified_exec", "browser_use", "computer_use", "apps", "plugins", "hooks", "multi_agent",
    "image_generation", "view_image",
)


class CliError(RuntimeError):
    pass


_lock = threading.Lock()
_cooling_until: dict[str, float] = {}
_last_error: dict[str, str] = {}
_spare: "_Process | None" = None
_spare_timer: threading.Timer | None = None


def can_chat(slug: str) -> bool:
    if slug not in CHAT_PROVIDERS:
        return False
    return not (slug in PERSONAL_BUILD_ONLY and getattr(sys, "frozen", False))


def selected() -> provider_auth.ProviderSpec | None:
    slug = os.getenv("NIKKI_LLM_PROVIDER", "").strip().lower()
    return provider_auth.SPECS_BY_SLUG[slug] if can_chat(slug) else None


def selected_model(spec: provider_auth.ProviderSpec) -> str:
    model = os.getenv("NIKKI_CLI_MODEL", "").strip()
    return model if _MODEL_RE.match(model) else spec.default_model


def is_endpoint(base_url: str) -> bool:
    return base_url.startswith(SCHEME)


def endpoint() -> Endpoint | None:
    spec = selected()
    if spec is None or _cooling_until.get(spec.slug, 0.0) > time.monotonic():
        return None
    if not shutil.which(spec.cli_binary):
        return None
    return Endpoint(f"{SCHEME}{spec.slug}", selected_model(spec), "", False)


def ready() -> bool:
    return endpoint() is not None


def last_error(slug: str) -> str:
    return _last_error.get(slug, "")


def clear_errors() -> None:
    _cooling_until.clear()
    _last_error.clear()


def _text(content) -> str:
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        return "\n".join(
            str(part.get("text") or "") for part in content if isinstance(part, dict) and part.get("type") == "text"
        ).strip()
    return ""


def render(messages: list[dict]) -> str:
    instructions, turns = [], []
    for message in messages:
        text = _text(message.get("content"))
        if not text:
            continue
        role = message.get("role")
        if role == "system":
            instructions.append(text)
        else:
            turns.append(f"{'Nikki' if role == 'assistant' else 'User'}: {text}")
    return (
        "<instructions>\n" + "\n\n".join([*instructions, _NO_TOOLS]) + "\n</instructions>\n\n"
        "<conversation>\n" + "\n\n".join(turns) + "\n</conversation>\n\n"
        "Write the reply to the last User message now, in the format the instructions ask for."
    )


def command(slug: str, path: str, model: str, effort: str = "") -> list[str]:
    effort = provider_auth.normalize_effort(effort) or "low"
    if not _MODEL_RE.match(model):
        raise CliError(f"'{model}' is not a usable model name")
    pick = [] if model == CLI_DEFAULT_MODEL else ["--model", model]
    if slug == "claude":
        return [
            path, "-p", *pick, "--effort", effort, "--tools", "", "--safe-mode", "--strict-mcp-config",
            "--no-session-persistence", "--system-prompt", _SYSTEM,
            "--output-format", "stream-json", "--verbose", "--include-partial-messages",
        ]
    if slug == "antigravity":
        return [
            path, *pick, "--effort", effort, "--sandbox", "--disable-slash-commands", "--settings", _AGY_SETTINGS,
            "--input-format", "stream-json", "--output-format", "stream-json", "--print=",
        ]
    if slug == "codex":
        off = [arg for name in _CODEX_OFF for arg in ("--disable", name)]
        return [
            path, "exec", *pick, "-c", f'model_reasoning_effort="{effort}"', *off, "--sandbox", "read-only",
            "--ephemeral", "--skip-git-repo-check", "--ignore-user-config", "--ignore-rules",
            "--json", "--color", "never", "-",
        ]
    raise CliError(f"{slug} can't be used for conversation")


def _stdin_for(slug: str, prompt: str) -> bytes:
    if slug == "antigravity":
        line = json.dumps({"event": "user", "message": {"role": "user", "content": prompt}})
        return (line + "\n").encode("utf-8")
    return prompt.encode("utf-8")


def parse(slug: str, line: str) -> tuple[str, str] | None:
    """One line of a program's JSON output as ("delta" | "final" | "error", text)."""
    try:
        data = json.loads(line)
    except ValueError:
        return None
    if not isinstance(data, dict):
        return None
    if slug == "claude":
        if data.get("type") == "stream_event":
            event = data.get("event") or {}
            delta = event.get("delta") or {}
            if event.get("type") == "content_block_delta" and delta.get("type") == "text_delta":
                return "delta", str(delta.get("text") or "")
        elif data.get("type") == "result":
            text = str(data.get("result") or "")
            if data.get("is_error"):
                return "error", text or str(data.get("subtype") or "failed")
            return "final", text
        return None
    if slug == "antigravity":
        if data.get("event") == "step_update":
            step = data.get("step_update") or {}
            if step.get("step_type") == "agent_response" and step.get("text_delta"):
                return "delta", str(step["text_delta"])
        elif data.get("event") == "result":
            result = data.get("result") or {}
            if result.get("status") != "SUCCESS":
                return "error", str(result.get("error") or result.get("status") or "failed")
            return "final", str(result.get("response") or "")
        return None
    if slug == "codex":
        kind = data.get("type")
        if kind == "item.completed":
            item = data.get("item") or {}
            if item.get("type") == "agent_message" and item.get("text"):
                return "delta", str(item["text"])
        elif kind == "turn.completed":
            return "final", ""
        elif kind == "turn.failed":
            return "error", str((data.get("error") or {}).get("message") or "failed")
    return None


def _workdir() -> str:
    path = os.path.join(tempfile.gettempdir(), "nikki-ai-app")
    os.makedirs(path, exist_ok=True)
    return path


class _Process:
    def __init__(self, slug: str, cmd: list[str]) -> None:
        self.slug = slug
        self.cmd = cmd
        self.lines: queue.Queue[str | None] = queue.Queue()
        self.stderr: collections.deque[str] = collections.deque(maxlen=20)
        self._popen = subprocess.Popen(
            cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, shell=False,
            cwd=_workdir(), env=provider_auth.cli_environment(slug),
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0,
        )
        threading.Thread(target=self._read_stdout, name=f"{slug}-out", daemon=True).start()
        self._err_reader = threading.Thread(target=self._read_stderr, name=f"{slug}-err", daemon=True)
        self._err_reader.start()

    def _read_stdout(self) -> None:
        try:
            for raw in self._popen.stdout:
                self.lines.put(raw.decode("utf-8", "replace").strip())
        except (OSError, ValueError):
            pass
        self.lines.put(None)

    def _read_stderr(self) -> None:
        try:
            for raw in self._popen.stderr:
                self.stderr.append(raw.decode("utf-8", "replace").strip())
        except (OSError, ValueError):
            pass

    def complaint(self) -> str:
        self._err_reader.join(1.0)
        return " ".join(self.stderr)

    def alive(self) -> bool:
        return self._popen.poll() is None

    def send(self, prompt: str) -> None:
        def write() -> None:
            try:
                self._popen.stdin.write(_stdin_for(self.slug, prompt))
                self._popen.stdin.close()
            except (OSError, ValueError):
                pass

        threading.Thread(target=write, name=f"{self.slug}-in", daemon=True).start()

    def kill(self) -> None:
        if self.alive():
            try:
                self._popen.kill()
            except OSError:
                pass


def _drop_spare() -> None:
    global _spare, _spare_timer
    with _lock:
        spare, _spare = _spare, None
        timer, _spare_timer = _spare_timer, None
    if timer is not None:
        timer.cancel()
    if spare is not None:
        spare.kill()


atexit.register(_drop_spare)


def _take_process(slug: str, cmd: list[str]) -> _Process:
    global _spare
    with _lock:
        if _spare is not None and _spare.cmd == cmd and _spare.alive():
            taken, _spare = _spare, None
            return taken
    try:
        return _Process(slug, cmd)
    except OSError as exc:
        raise CliError(f"could not start {slug}: {exc}") from exc


def prewarm() -> None:
    """Antigravity needs about six seconds to start, so one started copy waits
    for the next reply. It stops after ten idle minutes, or when another
    provider is chosen."""
    global _spare, _spare_timer
    from nikki.core import resources

    chosen = endpoint()
    if chosen is None or chosen.base_url != f"{SCHEME}antigravity" or resources.tiny_machine():
        _drop_spare()
        return
    try:
        path = shutil.which(provider_auth.SPECS_BY_SLUG["antigravity"].cli_binary) or ""
        cmd = command("antigravity", path, chosen.model, os.getenv("NIKKI_REASONING_EFFORT", ""))
        with _lock:
            if _spare is not None and _spare.cmd == cmd and _spare.alive():
                return
        _drop_spare()
        fresh = _Process("antigravity", cmd)
    except (CliError, OSError):
        return
    timer = threading.Timer(SPARE_IDLE_S, _drop_spare)
    timer.daemon = True
    with _lock:
        extra, _spare = _spare, fresh
        old_timer, _spare_timer = _spare_timer, timer
    timer.start()
    if old_timer is not None:
        old_timer.cancel()
    if extra is not None:
        extra.kill()


def prewarm_in_background() -> None:
    threading.Thread(target=prewarm, name="cli-brain-prewarm", daemon=True).start()


def _explain(slug: str, detail: str) -> str:
    label = provider_auth.SPECS_BY_SLUG[slug].label
    clean = provider_auth._safe_excerpt(detail, limit=220)
    if _LIMIT_RE.search(detail):
        return f"{label} is signed in but out of usage right now: {clean}"
    if _LOGIN_RE.search(detail):
        return f"{label} needs you to sign in again: {clean}"
    return f"{label} didn't answer: {clean or 'no output'}"


def _run(slug: str, model: str, messages: list[dict], timeout: float, effort: str):
    path = shutil.which(provider_auth.SPECS_BY_SLUG[slug].cli_binary)
    if not path:
        raise CliError(f"{provider_auth.SPECS_BY_SLUG[slug].cli_binary} is not installed")
    deadline = time.monotonic() + timeout
    process = _take_process(slug, command(slug, path, model, effort))
    yielded = False
    try:
        process.send(render(messages))
        while True:
            try:
                line = process.lines.get(timeout=max(0.0, deadline - time.monotonic()))
            except queue.Empty:
                raise CliError(f"no complete answer within {timeout:.0f} seconds") from None
            if line is None:
                if yielded:
                    return
                raise CliError(process.complaint() or "it closed without an answer")
            event = parse(slug, line)
            if event is None:
                continue
            kind, text = event
            if kind == "error":
                raise CliError(text)
            if kind == "final":
                if not yielded and text.strip():
                    yielded = True
                    yield text
                if not yielded:
                    raise CliError("it sent an empty answer")
                return
            if text:
                yielded = True
                yield text
    finally:
        process.kill()


def stream(chosen: Endpoint, messages: list[dict], timeout: float):
    """Pieces of the reply as they arrive. Raises CliError when the program
    fails; the provider is then skipped for a while so the next replies don't
    wait for it."""
    slug = chosen.base_url[len(SCHEME):]
    started = time.monotonic()
    status = "cancelled"
    try:
        yield from _run(slug, chosen.model, messages, timeout, os.getenv("NIKKI_REASONING_EFFORT", ""))
        status = "ok"
        _last_error.pop(slug, None)
    except CliError as exc:
        status = "error"
        detail = str(exc)
        _last_error[slug] = _explain(slug, detail)
        pause = LIMIT_COOLDOWN_S if _LIMIT_RE.search(detail) or _LOGIN_RE.search(detail) else COOLDOWN_S
        _cooling_until[slug] = time.monotonic() + pause
        print(f"Nikki: {_last_error[slug]} -- using the next brain for {pause / 60:.0f} min.", flush=True)
        raise
    finally:
        debug_log.log(
            "llm", action="cli", status=status, provider=slug, model=chosen.model,
            duration_s=round(time.monotonic() - started, 3),
        )
        if slug == "antigravity" and status != "error":
            prewarm_in_background()


def complete(chosen: Endpoint, messages: list[dict], timeout: float) -> str | None:
    try:
        return "".join(stream(chosen, messages, timeout)).strip() or None
    except CliError:
        return None


def test(slug: str, model: str, effort: str = "", timeout: float = TEST_TIMEOUT_S) -> tuple[bool, str]:
    """A real one-line reply from the provider, for the Test button."""
    label = provider_auth.SPECS_BY_SLUG[slug].label
    if not can_chat(slug):
        return False, f"Nikki can't chat through {label} yet."
    started = time.monotonic()
    ask = [{"role": "user", "content": "Say hello in five words or fewer."}]
    try:
        reply = "".join(_run(slug, model, ask, timeout, effort)).strip()
    except CliError as exc:
        _last_error[slug] = _explain(slug, str(exc))
        return False, _last_error[slug]
    _cooling_until.pop(slug, None)
    _last_error.pop(slug, None)
    shown = provider_auth._safe_excerpt(reply, limit=80)
    return True, f"{label} answered in {time.monotonic() - started:.1f} s: “{shown}”"

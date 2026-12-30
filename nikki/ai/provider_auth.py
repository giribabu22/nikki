"""Unified AI provider catalog and auth-status integration for Nikki.

Single source of truth used by `nikki.ai.llm`, onboarding, Hub (Home, AI setup,
Settings), and the right-click menu.

Security rules:
- Never reads raw OAuth token files, credential caches, or keyrings belonging to
  external CLI agents.
- Queries CLI auth state only through each CLI's documented read-only status
  subcommand (`shell=False`, `stdin=DEVNULL`, short timeout, redacted output).
- Resolves API keys only from Nikki's encrypted keystore, `NIKKI_LLM_API_KEY`, or
  standard provider environment variables matching the active endpoint host.
- Never returns or logs raw API key values in status objects or summaries.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass

from nikki.core import keystore, redact

REASONING_EFFORTS: tuple[tuple[str, str], ...] = (
    ("low", "Low"),
    ("medium", "Medium"),
    ("high", "High"),
    ("xhigh", "XHigh"),
)
VALID_REASONING_EFFORTS: frozenset[str] = frozenset(key for key, _ in REASONING_EFFORTS)

_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_NOT_LOGGED_IN_RE = re.compile(r"\b(not\s+logged\s+in|not\s+signed\s+in|unauthenticated|logged\s+out|signed\s+out)\b", re.I)
_LOGGED_IN_RE = re.compile(r"\b(logged\s+in|signed\s+in|authenticated)\b", re.I)
_ANSI_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
_LOCAL_PLACEHOLDER_KEYS = frozenset({"", "ollama", "lm-studio", "local"})


@dataclass(frozen=True)
class QuickModel:
    label: str
    model_id: str


@dataclass(frozen=True)
class ProviderSpec:
    slug: str
    label: str
    kind: str  # "api" | "local" | "cli"
    combo_index: int | None = None
    base_url: str = ""
    default_model: str = ""
    key_placeholder: str = ""
    key_url: str = ""
    env_key_names: tuple[str, ...] = ()
    cli_binary: str = ""
    auth_status_args: tuple[str, ...] = ()
    login_args: tuple[str, ...] = ()
    logout_args: tuple[str, ...] = ()
    transport_note: str = ""
    quick_models: tuple[QuickModel, ...] = ()


@dataclass(frozen=True)
class CliAuthStatus:
    slug: str
    binary_path: str | None
    state: str  # "not_installed" | "signed_in" | "signed_out" | "unknown" | "timeout" | "error"
    account: str = ""
    detail: str = ""


@dataclass(frozen=True)
class ProviderAuthStatus:
    slug: str
    label: str
    kind: str  # "api" | "local" | "cli"
    state: str  # "signed_in" | "signed_out" | "configured" | "missing_key" | "local_ready" | "local_offline" | "not_installed" | "unknown" | "timeout" | "error"
    account: str = ""
    source: str = ""
    detail: str = ""
    binary_path: str | None = None


API_PROVIDER_COMBO_ITEMS: tuple[tuple[int, str, str], ...] = (
    (0, "ollama", "Ollama: free and private, on this PC (recommended)"),
    (1, "lm_studio", "LM Studio: if you already use it"),
    (2, "gemini", "Google Gemini: cloud, needs a free API key"),
    (3, "custom", "Other AI server"),
    (4, "builtin", "Built-in brain (experimental)"),
    (5, "openai", "OpenAI: cloud API (needs an API key)"),
    (6, "anthropic", "Anthropic: cloud API (needs an API key)"),
)

PROVIDER_SPECS: tuple[ProviderSpec, ...] = (
    ProviderSpec(
        slug="antigravity",
        label="Antigravity",
        kind="cli",
        cli_binary="agy",
        auth_status_args=("login", "--status"),
        login_args=("login",),
        logout_args=("logout",),
        default_model="gemini-4-hydrogen",
        transport_note="Conversation through your Antigravity sign-in (agy).",
        quick_models=(
            QuickModel("Gemini Helium", "gemini-helium"),
            QuickModel("Gemini Hydrogen", "gemini-4-hydrogen"),
        ),
    ),
    ProviderSpec(
        slug="codex",
        label="Codex",
        kind="cli",
        cli_binary="codex",
        auth_status_args=("login", "status"),
        login_args=("login",),
        logout_args=("logout",),
        default_model="default",
        transport_note="Conversation through your ChatGPT sign-in (codex).",
        quick_models=(
            QuickModel("Codex default", "default"),
            QuickModel("GPT-6.3 Astra", "gpt-6.3-astra"),
            QuickModel("GPT-6 Luna", "gpt-6-luna"),
        ),
    ),
    ProviderSpec(
        slug="claude",
        label="Claude",
        kind="cli",
        cli_binary="claude",
        auth_status_args=("auth", "status"),
        login_args=("auth", "login"),
        logout_args=("auth", "logout"),
        default_model="sonnet",
        transport_note="Conversation through your Claude sign-in (claude).",
        quick_models=(
            QuickModel("Claude Sonnet", "sonnet"),
            QuickModel("Claude Haiku", "haiku"),
            QuickModel("Claude Opus", "opus"),
        ),
    ),
    ProviderSpec(
        slug="cursor",
        label="Cursor",
        kind="cli",
        cli_binary="cursor-agent",
        auth_status_args=("status",),
        login_args=("login",),
        logout_args=("logout",),
        default_model="auto",
        transport_note="Cursor (cursor-agent) sign-in status only; Nikki can't chat through it yet.",
        quick_models=(QuickModel("Auto", "auto"),),
    ),
    ProviderSpec(
        slug="opencode",
        label="OpenCode",
        kind="cli",
        cli_binary="opencode",
        auth_status_args=("auth", "list"),
        login_args=("auth", "login"),
        logout_args=("auth", "logout"),
        default_model="default",
        transport_note="OpenCode (opencode) sign-in status only; Nikki can't chat through it yet.",
        quick_models=(QuickModel("Default", "default"),),
    ),
    ProviderSpec(
        slug="grok",
        label="Grok",
        kind="cli",
        cli_binary="grok",
        auth_status_args=("whoami",),
        login_args=("login",),
        logout_args=("logout",),
        default_model="grok-3",
        transport_note="Grok (grok) sign-in status only; Nikki can't chat through it yet.",
        quick_models=(
            QuickModel("Grok 3", "grok-3"),
            QuickModel("Grok 3 mini", "grok-3-mini"),
        ),
    ),
    ProviderSpec(
        slug="kiro",
        label="Kiro",
        kind="cli",
        cli_binary="kiro-cli",
        auth_status_args=("whoami",),
        login_args=("login",),
        logout_args=("logout",),
        default_model="default",
        transport_note="Kiro (kiro-cli) sign-in status only; Nikki can't chat through it yet.",
        quick_models=(QuickModel("Default", "default"),),
    ),
    ProviderSpec(
        slug="pi",
        label="Pi",
        kind="cli",
        cli_binary="pi",
        default_model="default",
        transport_note="Pi (pi) sign-in status only; Nikki can't chat through it yet.",
        quick_models=(QuickModel("Default", "default"),),
    ),
    ProviderSpec(
        slug="openai",
        label="OpenAI",
        kind="api",
        combo_index=5,
        base_url="https://api.openai.com/v1",
        default_model="gpt-4o-mini",
        key_placeholder="sk-...",
        key_url="https://platform.openai.com/api-keys",
        env_key_names=("OPENAI_API_KEY",),
        transport_note="OpenAI cloud API using your API key (encrypted locally or OPENAI_API_KEY).",
        quick_models=(
            QuickModel("GPT-4o mini", "gpt-4o-mini"),
            QuickModel("GPT-4o", "gpt-4o"),
            QuickModel("o4-mini", "o4-mini"),
        ),
    ),
    ProviderSpec(
        slug="anthropic",
        label="Anthropic",
        kind="api",
        combo_index=6,
        base_url="https://api.anthropic.com/v1",
        default_model="claude-sonnet-5-6",
        key_placeholder="sk-ant-...",
        key_url="https://console.anthropic.com/settings/keys",
        env_key_names=("ANTHROPIC_API_KEY",),
        transport_note="Anthropic OpenAI-compatible API endpoint (encrypted locally or ANTHROPIC_API_KEY).",
        quick_models=(
            QuickModel("Claude Sonnet 5.6", "claude-sonnet-5-6"),
            QuickModel("Claude Haiku 5.5", "claude-haiku-5-5"),
            QuickModel("Claude Opus 5.6", "claude-opus-5-6"),
        ),
    ),
    ProviderSpec(
        slug="gemini",
        label="Gemini",
        kind="api",
        combo_index=2,
        base_url="https://generativelanguage.googleapis.com/v1beta/openai",
        default_model="gemini-2.5-flash",
        key_placeholder="AIza...",
        key_url="https://aistudio.google.com/app/apikey",
        env_key_names=("GEMINI_API_KEY", "GOOGLE_API_KEY"),
        transport_note="Google Gemini OpenAI-compatible API (encrypted locally or GEMINI_API_KEY).",
        quick_models=(
            QuickModel("Gemini 2.5 Flash", "gemini-2.5-flash"),
            QuickModel("Gemini 2.5 Pro", "gemini-2.5-pro"),
            QuickModel("Gemini Helium", "gemini-4-helium"),
            QuickModel("Gemini Hydrogen", "gemini-4-hydrogen"),
        ),
    ),
    ProviderSpec(
        slug="ollama",
        label="Ollama",
        kind="local",
        combo_index=0,
        base_url="http://127.0.0.1:11434/v1",
        default_model="llama3.2:3b",
        key_placeholder="Not needed for Ollama",
        transport_note="Ollama runs privately on this PC. Nothing leaves your computer.",
        quick_models=(
            QuickModel("Llama 3.2 · 3B", "llama3.2:3b"),
            QuickModel("Qwen 2.5 · 3B", "qwen2.5:3b"),
            QuickModel("DeepSeek R1 · 1.5B", "deepseek-r1:1.5b"),
        ),
    ),
    ProviderSpec(
        slug="lm_studio",
        label="LM Studio",
        kind="local",
        combo_index=1,
        base_url="http://127.0.0.1:1234/v1",
        default_model="local-model",
        key_placeholder="Not needed for LM Studio",
        transport_note="In LM Studio, start its local server, then press Test.",
        quick_models=(QuickModel("Local model", "local-model"),),
    ),
    ProviderSpec(
        slug="builtin",
        label="Built-in",
        kind="local",
        combo_index=4,
        base_url="http://127.0.0.1:9379/v1",
        default_model="gemma4-e2b",
        key_placeholder="Not needed for built-in brain",
        transport_note="Experimental brain built into Nikki. Start it on the Built-in brain row.",
        quick_models=(QuickModel("Gemma 4 E2B", "gemma4-e2b"),),
    ),
    ProviderSpec(
        slug="custom",
        label="Custom",
        kind="api",
        combo_index=3,
        base_url="",
        default_model="",
        key_placeholder="API key (if required)",
        transport_note="Any OpenAI-compatible HTTP server address, model ID, and key.",
        quick_models=(),
    ),
)

SPECS_BY_SLUG: dict[str, ProviderSpec] = {spec.slug: spec for spec in PROVIDER_SPECS}
SPECS_BY_COMBO_INDEX: dict[int, ProviderSpec] = {
    spec.combo_index: spec for spec in PROVIDER_SPECS if spec.combo_index is not None
}


def spec_for_combo_index(index: int) -> ProviderSpec:
    return SPECS_BY_COMBO_INDEX.get(index, SPECS_BY_SLUG["ollama"])


def infer_combo_index(url: str, backend: str = "cloud", has_key: bool = False, saved_slug: str = "") -> int:
    slug = (saved_slug or "").strip().lower()
    if slug in SPECS_BY_SLUG and SPECS_BY_SLUG[slug].combo_index is not None:
        return int(SPECS_BY_SLUG[slug].combo_index)  # type: ignore[arg-type]

    low_url = (url or "").strip().lower()
    low_backend = (backend or "cloud").strip().lower()
    if "11434" in low_url or "ollama" in low_url:
        return 0
    if "1234" in low_url:
        return 1
    if low_backend == "local":
        return 4
    if "api.openai.com" in low_url:
        return 5
    if "api.anthropic.com" in low_url:
        return 6
    if low_url and "googleapis.com" not in low_url:
        return 3
    if has_key or "googleapis.com" in low_url:
        return 2
    return 0


def active_provider_spec(environ=None) -> ProviderSpec:
    env = os.environ if environ is None else environ
    url = str(env.get("NIKKI_LLM_BASE_URL") or "").strip()
    backend = str(env.get("NIKKI_LLM_BACKEND") or "cloud").strip()
    saved_slug = str(env.get("NIKKI_LLM_PROVIDER") or "").strip()
    raw_key = str(env.get("NIKKI_LLM_API_KEY") or "").strip()
    has_key = raw_key not in _LOCAL_PLACEHOLDER_KEYS
    return spec_for_combo_index(infer_combo_index(url, backend=backend, has_key=has_key, saved_slug=saved_slug))


def normalize_effort(value: str) -> str:
    low = (value or "").strip().lower()
    return low if low in VALID_REASONING_EFFORTS else ""


def _spec_for_url(url: str) -> ProviderSpec | None:
    low = (url or "").strip().lower()
    if "api.openai.com" in low:
        return SPECS_BY_SLUG["openai"]
    if "api.anthropic.com" in low:
        return SPECS_BY_SLUG["anthropic"]
    if "googleapis.com" in low:
        return SPECS_BY_SLUG["gemini"]
    return None


def resolve_api_key_with_source(
    url: str = "",
    *,
    slug: str = "",
    environ=None,
    get_secret_fn=None,
) -> tuple[str, str]:
    """Return `(key, source_label)` without ever logging or exposing `key` in UI text.

    Resolution order:
    1. Provider-specific env var (`OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `GEMINI_API_KEY`, `GOOGLE_API_KEY`)
       when explicitly querying a matching provider slug/URL and `NIKKI_LLM_API_KEY` isn't set.
    2. `NIKKI_LLM_API_KEY` in environment (when configured for the active endpoint).
    3. Nikki's encrypted keystore (`NIKKI_LLM_API_KEY`) when it matches the active endpoint.
    """
    env = os.environ if environ is None else environ
    spec = SPECS_BY_SLUG.get(slug) if slug else _spec_for_url(url)
    if spec is None and not url:
        spec = active_provider_spec(env)
    active = active_provider_spec(env)
    matches_active = spec is None or spec.slug == active.slug

    if matches_active:
        direct = str(env.get("NIKKI_LLM_API_KEY") or "").strip()
        if direct not in _LOCAL_PLACEHOLDER_KEYS:
            return direct, "NIKKI_LLM_API_KEY"
        if get_secret_fn is not None or environ is None:
            reader = get_secret_fn or keystore.get_secret
            try:
                stored = str(reader("NIKKI_LLM_API_KEY") or "").strip()
            except Exception:
                stored = ""
            if stored not in _LOCAL_PLACEHOLDER_KEYS:
                return stored, "encrypted store"

    if spec is not None:
        for env_name in spec.env_key_names:
            val = str(env.get(env_name) or "").strip()
            if val not in _LOCAL_PLACEHOLDER_KEYS:
                return val, env_name
    return "", ""


def resolve_api_key(url: str = "", *, slug: str = "", environ=None, get_secret_fn=None) -> str:
    key, _src = resolve_api_key_with_source(url, slug=slug, environ=environ, get_secret_fn=get_secret_fn)
    return key


def scan_cli_providers(which_fn=shutil.which) -> dict[str, str | None]:
    """Check which local CLI providers are present on PATH. Read-only; never executes them."""
    found: dict[str, str | None] = {}
    for spec in PROVIDER_SPECS:
        if spec.kind == "cli" and spec.cli_binary:
            found[spec.slug] = which_fn(spec.cli_binary)
    return found


_API_KEY_NAMES: dict[str, tuple[str, ...]] = {
    "claude": ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN"),
    "codex": ("OPENAI_API_KEY",),
    "antigravity": ("GEMINI_API_KEY", "GOOGLE_API_KEY"),
}


def cli_environment(slug: str) -> dict[str, str]:
    """The environment for a CLI provider: without Nikki's own secrets, and
    without API keys that would bill a key instead of using the sign-in."""
    dropped = {*redact.KNOWN_SECRET_NAMES, *_API_KEY_NAMES.get(slug, ()), "CLAUDECODE"}
    return {name: value for name, value in os.environ.items() if name not in dropped}


def _default_cli_runner(cmd: list[str], timeout: float, slug: str = "") -> subprocess.CompletedProcess[str]:
    kwargs: dict = {
        "env": cli_environment(slug),
        "capture_output": True,
        "text": True,
        "encoding": "utf-8",
        "errors": "replace",
        "stdin": subprocess.DEVNULL,
        "timeout": timeout,
        "shell": False,
    }
    if sys.platform == "win32":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    return subprocess.run(cmd, **kwargs)


def _safe_excerpt(text: str, limit: int = 120) -> str:
    cleaned = _ANSI_RE.sub("", text or "").strip()
    cleaned = " ".join(cleaned.split())
    cleaned = redact.redact_text(cleaned)
    return cleaned[:limit] + ("…" if len(cleaned) > limit else "")


def _parse_cli_auth_output(slug: str, binary_path: str, rc: int, stdout: str, stderr: str) -> CliAuthStatus:
    raw = (stdout or "").strip() or (stderr or "").strip()
    clean_raw = _ANSI_RE.sub("", raw).strip()

    if clean_raw.startswith("{"):
        try:
            data = json.loads(clean_raw)
        except ValueError:
            data = None
        if isinstance(data, dict):
            logged_in = data.get("loggedIn")
            if logged_in is None:
                logged_in = data.get("authenticated")
            email = str(data.get("email") or data.get("account") or "").strip()
            email_match = _EMAIL_RE.search(email)
            safe_account = email_match.group(0) if email_match else ""
            meta_parts = [
                str(data.get(k)).strip()
                for k in ("authMethod", "subscriptionType", "apiProvider")
                if isinstance(data.get(k), str) and data.get(k).strip()
            ]
            detail = _safe_excerpt(" · ".join(meta_parts)) if meta_parts else ""
            if logged_in is True or (logged_in is None and rc == 0 and safe_account):
                return CliAuthStatus(slug, binary_path, "signed_in", account=safe_account, detail=detail)
            if logged_in is False:
                return CliAuthStatus(slug, binary_path, "signed_out", account="", detail=detail or "Not signed in")

    redacted = _safe_excerpt(clean_raw)
    email_match = _EMAIL_RE.search(redacted)
    account = email_match.group(0) if email_match else ""

    if _NOT_LOGGED_IN_RE.search(clean_raw):
        return CliAuthStatus(slug, binary_path, "signed_out", detail=redacted or "Not signed in")
    if rc == 0 and (account or _LOGGED_IN_RE.search(clean_raw) or slug == "antigravity" or (slug == "opencode" and clean_raw)):
        return CliAuthStatus(slug, binary_path, "signed_in", account=account, detail=redacted)
    if rc != 0:
        return CliAuthStatus(slug, binary_path, "signed_out" if rc == 1 else "error", detail=redacted or f"Exited with code {rc}")
    return CliAuthStatus(slug, binary_path, "unknown", account=account, detail=redacted)


def probe_cli_auth(
    spec: ProviderSpec,
    *,
    which_fn=shutil.which,
    runner=None,
    timeout: float = 5.0,
) -> CliAuthStatus:
    """Query one CLI provider's documented read-only auth status subcommand."""
    path = which_fn(spec.cli_binary) if spec.cli_binary else None
    if not path:
        return CliAuthStatus(spec.slug, None, "not_installed")
    if not spec.auth_status_args:
        return CliAuthStatus(spec.slug, path, "unknown", detail="No read-only status command configured")
    run_fn = runner or (lambda cmd, limit: _default_cli_runner(cmd, limit, spec.slug))
    try:
        proc = run_fn([path, *spec.auth_status_args], timeout)
    except subprocess.TimeoutExpired:
        return CliAuthStatus(spec.slug, path, "timeout", detail=f"Status check timed out after {int(timeout)}s")
    except OSError as exc:
        return CliAuthStatus(spec.slug, path, "error", detail=_safe_excerpt(str(exc)))
    return _parse_cli_auth_output(spec.slug, path, proc.returncode, proc.stdout, proc.stderr)


def scan_cli_auth_statuses(
    *,
    which_fn=shutil.which,
    runner=None,
    timeout: float = 5.0,
) -> dict[str, CliAuthStatus]:
    results: dict[str, CliAuthStatus] = {}
    for spec in PROVIDER_SPECS:
        if spec.kind == "cli":
            results[spec.slug] = probe_cli_auth(spec, which_fn=which_fn, runner=runner, timeout=timeout)
    return results


def probe_api_provider_auth(
    spec: ProviderSpec,
    *,
    environ=None,
    get_secret_fn=None,
    ollama_running_fn=None,
    local_ready_fn=None,
) -> ProviderAuthStatus:
    """Inspect auth/readiness for an API or local provider without exposing secret values."""
    if spec.kind == "local":
        if spec.slug == "ollama":
            try:
                running = ollama_running_fn() if ollama_running_fn is not None else _ollama_running()
            except Exception:
                running = False
            return ProviderAuthStatus(
                slug=spec.slug,
                label=spec.label,
                kind=spec.kind,
                state="local_ready" if running else "local_offline",
                source="local",
                detail="Running on this PC · no key needed" if running else "Ollama stopped · no key needed",
            )
        if spec.slug == "builtin":
            try:
                ready = local_ready_fn() if local_ready_fn is not None else _local_brain_ready()
            except Exception:
                ready = False
            return ProviderAuthStatus(
                slug=spec.slug,
                label=spec.label,
                kind=spec.kind,
                state="local_ready" if ready else "local_offline",
                source="local",
                detail="Built-in brain running · no key needed" if ready else "Built-in brain off · no key needed",
            )
        return ProviderAuthStatus(
            slug=spec.slug,
            label=spec.label,
            kind=spec.kind,
            state="unknown",
            source="local",
            detail="Local server · no key needed",
        )

    key, source = resolve_api_key_with_source(
        spec.base_url,
        slug=spec.slug,
        environ=environ,
        get_secret_fn=get_secret_fn,
    )
    if key:
        return ProviderAuthStatus(
            slug=spec.slug,
            label=spec.label,
            kind=spec.kind,
            state="configured",
            source=source,
            detail=f"API key configured ({source})",
        )
    env_hint = f" or {spec.env_key_names[0]}" if spec.env_key_names else ""
    return ProviderAuthStatus(
        slug=spec.slug,
        label=spec.label,
        kind=spec.kind,
        state="missing_key",
        detail=f"No API key configured (set in UI{env_hint})",
    )


def _ollama_running() -> bool:
    from nikki.ai import ollama_client

    return ollama_client.is_running()


def _local_brain_ready() -> bool:
    from nikki.ai import local_brain

    return local_brain.ready()


def scan_all_providers(
    *,
    probe_cli: bool = True,
    which_fn=shutil.which,
    runner=None,
    environ=None,
    get_secret_fn=None,
    ollama_running_fn=None,
    local_ready_fn=None,
) -> dict[str, ProviderAuthStatus]:
    """Return normalized auth/readiness status across all 15 providers."""
    statuses: dict[str, ProviderAuthStatus] = {}
    for spec in PROVIDER_SPECS:
        if spec.kind == "cli":
            if probe_cli:
                cli_st = probe_cli_auth(spec, which_fn=which_fn, runner=runner)
                statuses[spec.slug] = ProviderAuthStatus(
                    slug=spec.slug,
                    label=spec.label,
                    kind=spec.kind,
                    state=cli_st.state,
                    account=cli_st.account,
                    source=spec.cli_binary,
                    detail=cli_st.detail,
                    binary_path=cli_st.binary_path,
                )
            else:
                path = which_fn(spec.cli_binary) if spec.cli_binary else None
                statuses[spec.slug] = ProviderAuthStatus(
                    slug=spec.slug,
                    label=spec.label,
                    kind=spec.kind,
                    state="unknown" if path else "not_installed",
                    source=spec.cli_binary,
                    detail="Installed on PATH" if path else f"{spec.cli_binary} not found on PATH",
                    binary_path=path,
                )
        else:
            statuses[spec.slug] = probe_api_provider_auth(
                spec,
                environ=environ,
                get_secret_fn=get_secret_fn,
                ollama_running_fn=ollama_running_fn,
                local_ready_fn=local_ready_fn,
            )
    return statuses


def summary_counts(statuses: dict[str, ProviderAuthStatus]) -> str:
    """Short human-readable summary for Home, Settings, and Menu."""
    cli_signed_in = sum(1 for s in statuses.values() if s.kind == "cli" and s.state == "signed_in")
    api_ready = sum(1 for s in statuses.values() if s.kind == "api" and s.state == "configured")
    local_ready = sum(1 for s in statuses.values() if s.kind == "local" and s.state == "local_ready")
    parts: list[str] = []
    if local_ready:
        parts.append(f"{local_ready} local ready")
    if api_ready:
        parts.append(f"{api_ready} API key{'s' if api_ready != 1 else ''}")
    if cli_signed_in:
        parts.append(f"{cli_signed_in} CLI signed in")
    return " · ".join(parts) if parts else "No AI provider connected yet"


def launch_cli_auth_command(
    spec: ProviderSpec,
    action: str,
    *,
    which_fn=shutil.which,
    popen_fn=None,
) -> tuple[bool, str]:
    """Run a CLI provider's documented `login` or `logout` command on explicit user click.

    Always uses `shell=False` with hardcoded args and a resolved executable path.
    """
    if spec.kind != "cli" or not spec.cli_binary:
        return False, f"{spec.label} is not a CLI provider."
    args = spec.login_args if action == "login" else spec.logout_args if action == "logout" else ()
    if not args:
        return False, f"{spec.label} has no configured {action} command."
    path = which_fn(spec.cli_binary)
    if not path:
        return False, f"{spec.cli_binary} was not found on PATH."
    cmd = [path, *args]
    try:
        if popen_fn is not None:
            popen_fn(cmd)
        elif action == "login" and sys.platform == "win32":
            # Login flows often need an interactive console/browser URL output.
            creationflags = getattr(subprocess, "CREATE_NEW_CONSOLE", 0)
            subprocess.Popen(cmd, shell=False, creationflags=creationflags)
        else:
            kwargs: dict = {"stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL, "shell": False}
            if sys.platform == "win32":
                kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            subprocess.Popen(cmd, **kwargs)
    except OSError as exc:
        return False, _safe_excerpt(str(exc))
    verb = "Sign-in" if action == "login" else "Sign-out"
    return True, f"{verb} started for {spec.label} ({spec.cli_binary} {' '.join(args)})."

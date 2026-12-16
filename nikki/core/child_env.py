"""The environment Nikki hands to child processes: an allowlist, never a secret."""
from __future__ import annotations

import os
from collections.abc import Mapping

from nikki.core.redact import is_secret_name, secret_values

_ESSENTIAL = frozenset({
    "PATHEXT", "SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "COMSPEC", "TEMP", "TMP", "TMPDIR",
    "USERPROFILE", "HOMEDRIVE", "HOMEPATH", "HOME", "APPDATA", "LOCALAPPDATA", "PROGRAMDATA",
    "PROGRAMFILES", "PROGRAMFILES(X86)", "PROGRAMW6432", "ALLUSERSPROFILE", "PUBLIC",
    "NUMBER_OF_PROCESSORS", "OS", "USERNAME", "USERDOMAIN", "USERDOMAIN_ROAMINGPROFILE",
    "COMPUTERNAME", "LOGONSERVER", "SESSIONNAME", "DRIVERDATA", "ONEDRIVE",
    "USER", "LOGNAME", "SHELL", "LANG", "LANGUAGE", "TERM", "TZ", "DISPLAY", "WAYLAND_DISPLAY",
    "DBUS_SESSION_BUS_ADDRESS", "XAUTHORITY", "SSH_AUTH_SOCK", "SSH_AGENT_PID",
    "HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY", "ALL_PROXY",
    "SSL_CERT_FILE", "SSL_CERT_DIR", "REQUESTS_CA_BUNDLE", "CURL_CA_BUNDLE",
})
_KEEP_PREFIXES = (
    "PROCESSOR_", "COMMONPROGRAM", "LC_", "XDG_", "GIT_", "NODE_", "NPM_CONFIG_", "PYTHON",
    "VIRTUAL_ENV", "CONDA", "PIP_", "UV_", "DOCKER_", "JAVA_", "CARGO_", "RUSTUP_", "DOTNET_",
    "OLLAMA_", "CUDA_",
)
_KEEP_SUFFIXES = ("_HOME", "_ROOT", "PATH")


def _kept(upper: str, nikki_settings: bool) -> bool:
    if upper in _ESSENTIAL or upper.startswith(_KEEP_PREFIXES) or upper.endswith(_KEEP_SUFFIXES):
        return True
    return nikki_settings and upper.startswith("NIKKI_")


def child_env(
    *,
    nikki_settings: bool = False,
    extra: Mapping[str, str] | None = None,
    environ: Mapping[str, str] | None = None,
) -> dict[str, str]:
    env = os.environ if environ is None else environ
    secrets = secret_values(env)
    out: dict[str, str] = {}
    for name, value in env.items():
        upper = str(name).upper()
        if is_secret_name(upper) or not _kept(upper, nikki_settings):
            continue
        if any(secret in str(value) for secret in secrets):
            continue
        out[name] = value
    if extra:
        out.update({str(k): str(v) for k, v in extra.items()})
    return out

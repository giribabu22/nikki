from __future__ import annotations

from typing import Iterable, NamedTuple, Optional

from nikki.ai import local_brain, ollama_manager, smol_brain


class Endpoint(NamedTuple):
    base_url: str
    model: str
    api_key: str
    local: bool


ROLES = ("chat", "tools", "work", "research", "cloud")

_KEEP_ALIVE = {
    "chat": "30m",
    "tools": "5m",
    "work": "5m",
    "research": "5m",
}


def is_smol(endpoint: Endpoint) -> bool:
    return smol_brain.is_endpoint(endpoint.base_url) and endpoint.model == smol_brain.model_id()


def one_model_limit() -> bool:
    return ollama_manager.low_memory()


def keep_alive_for(role: str) -> str:
    return _KEEP_ALIVE.get(role, "5m")


def cloud_escalation_allowed() -> bool:
    from nikki.core import settings

    return settings.get_bool("NIKKI_AGENT_CLOUD_ESCALATE")


def _smol_endpoint() -> list[Endpoint]:
    if smol_brain.ready():
        return [Endpoint(smol_brain.base_url(), smol_brain.model_id(), "ollama", True)]
    return []


def _tools_endpoint() -> list[Endpoint]:
    tools = smol_brain.tools_model()
    if tools:
        return [Endpoint(smol_brain.base_url(), tools, "ollama", True)]
    return []


def endpoints_for(
    role: str,
    *,
    other_endpoints: Optional[Iterable[Endpoint]] = None,
    no_tools_models: Optional[set[str]] = None,
    allow_cloud: Optional[bool] = None,
) -> list[Endpoint]:
    rest_all = list(other_endpoints or ())
    if allow_cloud is False:
        rest_all = [e for e in rest_all if e.local]
    smol = _smol_endpoint()

    if role == "cloud":
        return [e for e in rest_all if not e.local]

    if role == "chat":
        rest = [
            e for e in rest_all
            if not any(e.base_url == s.base_url and e.model == s.model for s in smol)
        ]
        lead = [e for e in rest if e.local] if local_brain.mode() == "local" else []
        return lead + smol + [e for e in rest if e not in lead]

    lead = _tools_endpoint()
    rest = [
        e for e in rest_all
        if not any(e.base_url == l.base_url and e.model == l.model for l in lead)
    ]
    if role == "tools":
        blocked = no_tools_models or set()
        ordered = lead + ([] if lead else smol) + rest
        return [e for e in ordered if e.model not in blocked]

    return (lead + rest + smol) if lead else (smol + rest)


def tools_available(
    *,
    other_endpoints: Optional[Iterable[Endpoint]] = None,
    no_tools_models: Optional[set[str]] = None,
) -> bool:
    return any(
        not is_smol(e)
        for e in endpoints_for("tools", other_endpoints=other_endpoints, no_tools_models=no_tools_models)
    )


def pick(
    role: str,
    *,
    other_endpoints: Optional[Iterable[Endpoint]] = None,
    no_tools_models: Optional[set[str]] = None,
    allow_cloud: Optional[bool] = None,
) -> Optional[Endpoint]:
    candidates = endpoints_for(
        role,
        other_endpoints=other_endpoints,
        no_tools_models=no_tools_models,
        allow_cloud=allow_cloud,
    )
    return candidates[0] if candidates else None

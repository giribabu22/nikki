from __future__ import annotations

import os
from typing import Iterable, NamedTuple, Optional

from nikki.ai import local_brain, smol_brain
from nikki.core import resources


class Endpoint(NamedTuple):
    base_url: str
    model: str
    api_key: str
    local: bool


ROLES = ("chat", "tools", "work", "research", "cloud")


def is_smol(endpoint: Endpoint) -> bool:
    return smol_brain.is_endpoint(endpoint.base_url) and endpoint.model == smol_brain.model_id()


def one_model_limit() -> bool:
    forced = os.getenv("NIKKI_LOW_MEMORY", "").strip().lower()
    if forced in ("1", "true", "yes", "on"):
        return True
    if forced in ("0", "false", "no", "off"):
        return False
    return resources.execution_profile().max_loaded_models == 1


def keep_alive_for(role: str) -> str:
    prof = resources.execution_profile()
    if role == "chat":
        return prof.chat_keep_alive
    if role in ("tools", "work", "research"):
        return prof.tools_keep_alive
    return "5m"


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

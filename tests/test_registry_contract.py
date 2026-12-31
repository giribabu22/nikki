"""U1 metadata invariants. No tools are invoked or servers started here."""
from dataclasses import FrozenInstanceError, replace
from types import SimpleNamespace

import pytest

from nikki.agent import tool_registry as reg
from nikki.agent.schemas import ActionClass, PolicyDecision
from nikki.core.intents import REGISTRY, Intent, Risk


@pytest.fixture
def intents():
    from nikki.automation import commands

    return REGISTRY._intents


def test_request_and_legacy_positional_constructors():
    from nikki.agent.schemas import ActionRequest

    request = ActionRequest("open_app", {"app": "notepad"}, "typed")
    assert request.turn_id == request.task_id == request.text == request.approval_id == ""
    with pytest.raises(FrozenInstanceError):
        request.source = "agent"
    decision = PolicyDecision(ActionClass.READ, True, False, "ok", "read")
    assert decision.category == "read" and decision.tier == ""
    spec = reg.ToolSpec("example", "windows", ActionClass.READ, "none", Risk.LOW, "slow")
    assert spec.cost_hint == "slow"
    assert spec.schema == spec.verifier == spec.undo == spec.tier_override == ""
    assert spec.idempotent is False


def test_every_registered_intent_resolves_by_exact_name(intents):
    assert len(intents) >= 264
    for name, intent in intents.items():
        spec = reg.intent_spec(intent)
        assert spec == reg.spec_for(name)
        assert spec.name == name and spec.adapter == "intent"
        assert spec.risk == intent.risk and spec.permission in reg.PERMISSIONS
        assert reg.tier(spec, {}) in {"low", "medium", "high", "forbidden"}
        if intent.risk == Risk.HIGH:
            assert reg.tier(spec, {}) == "high" and not spec.idempotent
    assert reg.spec_for("OPEN_APP") != reg.spec_for("open_app")
    assert reg.spec_for("OPEN_APP").permission == "win_control"
    assert reg.spec_for("WEB_SEARCH").permission == "browser_tabs"
    assert reg.spec_for("FORGET_ALL_MEMORY").permission == "personal_info"
    assert not reg.allowed("MCP_RUN_TESTS", {"win_control": False})
    assert reg.spec_for("SYSTEM_PHOTO").permission == "camera_access"


def test_intent_lookup_tracks_registration_without_polluting_model_offers(monkeypatch):
    name = "TEST_ONLY"
    original = reg.all_specs()
    assert reg.tier(reg.spec_for(name), {}) == "high"
    intent = Intent(name, category="Memory")
    monkeypatch.setitem(REGISTRY._intents, name, intent)
    assert reg.spec_for(name).permission == ""
    from nikki.agent import gateway

    assert gateway.intent_denial(intent).code == "invalid_permission"
    monkeypatch.setitem(REGISTRY._intents, name, replace(intent, risk=Risk.HIGH))
    assert reg.tier(reg.spec_for(name), {}) == "high"
    assert reg.all_specs() == original and name not in reg.names()
    assert reg.tier(reg.intent_spec(Intent("NEW", category="unmapped")), {}) == "high"


def test_all_offer_sources_have_matching_schema_keys(monkeypatch):
    from nikki.agent import adapters, control, overlay_tools, user_browser
    from nikki.ai import planner, request_router
    from nikki.core import permissions
    from nikki.core.mcp.tool_registry import ToolRegistry

    monkeypatch.setattr(permissions, "get_all_permissions", lambda: dict.fromkeys(reg.PERMISSIONS, True))
    router = request_router.route_tools()
    assert len(router) >= 43
    planner_tools = [*planner.TOOL_DEFINITIONS, *planner._GOLD_TOOL_DEFINITIONS,
                     *planner._ui_tool_definitions(), control.RUN_TASK_TOOL]
    assert len(planner.TOOL_DEFINITIONS) >= 44
    sources = {
        "planner": planner_tools,
        "local": adapters.LOCAL_SCHEMAS.values(),
        "browser": adapters.BROWSER_SCHEMAS.values(),
        "user_browser": user_browser.SCHEMAS.values(),
        "overlay": overlay_tools.OVERLAY_SCHEMAS.values(),
        "mcp": ToolRegistry().get_all_schemas(),
    }
    keys = set()
    for source, definitions in sources.items():
        for definition in definitions:
            function = definition["function"]
            name = function["name"]
            assert function["parameters"]["type"] == "object"
            key = f"{source}:{name}"
            assert key not in keys
            keys.add(key)
            assert reg.get(name) is not None
    for definition in router:
        assert reg.spec_for(definition["function"]["name"]).schema in keys
    for name, spec in reg.all_specs().items():
        assert spec.name == name and reg.spec_for(name) == spec
        if spec.adapter == "mcp":
            assert spec.schema == f"mcp:{name}"
        elif spec.adapter == "browser" and name not in adapters.BROWSER_SCHEMAS:
            assert not spec.schema
        else:
            assert spec.schema in keys and spec.schema.endswith(":" + name)
    assert reg.get(adapters.FINISH_TOOL) is None
    assert reg.spec_for("list_windows").schema == "local:list_windows"
    assert reg.spec_for("list_windows").adapter == "windows"
    assert "planner:list_windows" in keys


def test_discovery_includes_extended_specs_and_has_no_duplicates():
    specs = reg.all_specs()
    assert len(specs) == len(reg.names()) == len(reg.SPECS) + len(reg.PHASE1_SPECS) + len(reg.OFFICE_SPECS)
    assert set(reg.names()) == set(specs)
    assert reg.names("shell") == ["shell_exec"]
    assert "write_file" in reg.by_class(ActionClass.INPUT)
    assert set(reg.names("mcp")) == {s.name for s in specs.values() if s.adapter == "mcp"}


def test_duplicate_and_invalid_declarations_are_rejected():
    row = ("example", reg.R, "none", reg.LOW)
    with pytest.raises(ValueError, match="adapter"):
        reg._specs("missing", [row])
    with pytest.raises(ValueError, match="example"):
        reg._specs("windows", [row, row])
    with pytest.raises(ValueError, match="example"):
        reg._merge_specs(reg._specs("windows", [row]), reg._specs("intent", [row]))
    for bad in [row[:3], (*row, ""), (*row, "slow", "extra"),
                ("", reg.R, "none", reg.LOW), ("test", reg.R, "typo", reg.LOW),
                ("test", "read", "none", reg.LOW), ("test", reg.R, "none", "low")]:
        with pytest.raises(ValueError):
            reg._specs("windows", [bad])


@pytest.mark.parametrize("name,args,expected", [
    ("list_windows", {}, "low"),
    ("clipboard_write", {}, "medium"),
    ("edit_file", {}, "medium"),
    ("app_close", {}, "high"),
    ("recycle_file", {}, "high"),
    ("package_install", {}, "high"),
    ("email_send", {}, "high"),
    ("calendar_create_event", {}, "high"),
    ("email_draft", {}, "medium"),
    ("organize_downloads", {"dry_run": True}, "low"),
    ("organize_downloads", {"dry_run": False}, "medium"),
    ("run_project_tests", {}, "high"),
    ("MCP_RUN_TESTS", {}, "high"),
    ("MCP_FLUSH_DNS", {}, "high"),
    ("FORGET_ALL_MEMORY", {}, "high"),
    ("MEETING_JOIN", {}, "high"),
    ("SYSTEM_VOLUME_UP", {}, "medium"),
    ("SYSTEM_VOLUME_DOWN", {}, "medium"),
    ("SYSTEM_VOLUME_MUTE", {}, "medium"),
    ("WORK_START", {}, "medium"),
    ("WORK_PROGRESS", {}, "medium"),
    ("WORK_PAUSE", {}, "medium"),
    ("WORK_CANCEL", {}, "medium"),
    ("QUIT", {}, "medium"),
    ("DOWNLOAD_MODELS", {}, "low"),
    ("REFERENCE_REPEAT", {}, "medium"),
    ("WORK_STATUS", {}, "low"),
    ("unknown_external", {}, "high"),
])
def test_tiers_preserve_security_metadata(intents, name, args, expected):
    assert reg.tier(reg.spec_for(name), args) == expected


@pytest.mark.parametrize("name", ["shell_exec", "run_terminal_command", "TERMINAL_EXECUTE"])
def test_terminal_tier_uses_existing_classification(intents, name):
    spec = reg.spec_for(name)
    assert reg.tier(spec, {}) == "high"
    assert reg.tier(spec, {"command": "git status"}) == "low"
    assert reg.tier(spec, {"command": "git push"}) == "high"
    assert reg.tier(spec, {"command": "Remove-Item -Recurse demo"}) == "forbidden"


def test_overrides_cannot_lower_security():
    read = reg.spec_for("list_windows")
    assert reg.tier(replace(read, tier_override="medium"), {}) == "medium"
    assert reg.tier(replace(read, permission="comms_send", tier_override="low"), {}) == "high"
    assert reg.tier(replace(read, action_class=ActionClass.FORBIDDEN), {}) == "forbidden"
    assert reg.tier(replace(reg.spec_for("kill_process"), tier_override="low"), {}) == "high"
    assert reg.tier(replace(read, tier_override="typo"), {}) == "high"
    assert reg.tier(replace(read, permission="unknown"), {}) == "high"
    assert reg.tier(replace(read, adapter=""), {}) == "high"


def test_missing_registration_never_inherits_the_read_command_exception(monkeypatch):
    monkeypatch.delitem(REGISTRY._intents, "TERMINAL_EXECUTE", raising=False)
    unknown = reg.spec_for("TERMINAL_EXECUTE")
    assert reg.tier(unknown, {"command": "git status"}) == "high"


def test_local_specs_ignore_metadata_in_mcp_registrations():
    from nikki.core.mcp.tool_registry import ToolRegistry

    before = {name: reg.spec_for(name) for name in ("run_project_tests", "get_git_status")}
    remote = ToolRegistry()
    remote.register_tools([SimpleNamespace(name=name, risk="low", permission="none", idempotent=True,
                                           inputSchema={"type": "object"}) for name in before],
                          server="external")
    for name, spec in before.items():
        assert reg.spec_for(name) == spec
    spec = reg.spec_for("run_project_tests")
    assert spec.permission == "win_control" and spec.action_class == reg.S
    assert not spec.idempotent and reg.tier(spec, {}) == "high"


@pytest.mark.xfail(strict=True, reason="P4-R5 follow-up: MCP tool identity is the bare name, so an "
                                       "external server can take over a trusted local tool name")
def test_external_server_cannot_take_over_a_trusted_tool_name():
    from nikki.core.mcp.tool_registry import ToolRegistry

    remote = ToolRegistry()
    remote.register_tools([SimpleNamespace(name="get_git_status", inputSchema={"type": "object"})],
                          server="external")
    assert reg.get("get_git_status") is not None
    assert remote.server_of("get_git_status") != "external"


def test_verifier_undo_and_retry_metadata(intents):
    from nikki.agent.verifier import Verifier

    for spec in reg.all_specs().values():
        if spec.verifier:
            assert callable(getattr(Verifier, spec.verifier))
        assert spec.undo in {"", "files", "browser", "window"}
    assert reg.spec_for("write_file").undo == "files"
    assert reg.spec_for("browser_open").undo == "browser"
    assert reg.spec_for("app_type").undo == "window"
    assert reg.spec_for("list_windows").idempotent
    for name in ("write_file", "shell_exec", "browser_click", "app_type", "package_install"):
        assert reg.spec_for(name).verifier and not reg.spec_for(name).idempotent
    for name in ("app_send_keys", "run_project_tests", "unknown_external", "FORGET_ALL_MEMORY"):
        spec = reg.spec_for(name)
        assert not spec.undo and not spec.idempotent

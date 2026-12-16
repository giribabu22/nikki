from __future__ import annotations

import pytest

from nikki.agent.adapters import LOCAL_SCHEMAS, OVERLAY_SCHEMAS as ADAPTERS_OVERLAY_SCHEMAS, OverlayAdapter as AdaptersOverlayAdapter
from nikki.agent.overlay_tools import OVERLAY_SCHEMAS, OverlayAdapter
from nikki.agent.schemas import AgentAction


class FakeBus:
    def __init__(self) -> None:
        self.events: list[tuple[str, dict]] = []

    def publish(self, event_name: str, **payload) -> None:
        self.events.append((event_name, dict(payload)))


def test_overlay_schemas_and_exports():
    expected = {
        "overlay_circle",
        "overlay_arrow",
        "overlay_pointer",
        "overlay_checklist",
        "overlay_text",
        "overlay_style",
        "overlay_clear",
    }
    assert set(OVERLAY_SCHEMAS) == expected
    assert ADAPTERS_OVERLAY_SCHEMAS is OVERLAY_SCHEMAS
    assert AdaptersOverlayAdapter is OverlayAdapter
    assert expected <= set(LOCAL_SCHEMAS)

    adapter = OverlayAdapter()
    assert adapter.name == "overlay"
    assert adapter.handles("overlay_circle")
    assert adapter.handles("overlay_clear")
    assert not adapter.handles("browser_click")
    assert not adapter.handles("")
    assert len(adapter.tool_schemas()) == 7
    assert [s["function"]["name"] for s in adapter.tool_schemas(["overlay_text"])] == ["overlay_text"]


def test_overlay_show_tools_publish_expected_payloads():
    published: list[tuple[str, dict]] = []
    adapter = OverlayAdapter(bus_publisher=lambda ev, **kw: published.append((ev, kw)))

    # 1. Circle (via tool_name, args signature)
    out_c = adapter.call(
        "overlay_circle",
        {"x": 320, "y": 180, "radius": 42, "label": "Click here", "color": "#00FFAA", "duration_ms": 3000, "id": "c1"},
    )
    assert out_c.ok
    assert published[-1] == (
        "coaching_overlay_show",
        {
            "id": "c1",
            "kind": "circle",
            "x": 320,
            "y": 180,
            "radius": 42,
            "label": "Click here",
            "text": "Click here",
            "color": "#00FFAA",
            "text_color": "#FFFFFF",
            "bg_color": "#0F172AD9",
            "opacity": 0.9,
            "duration_ms": 3000,
        },
    )

    # 2. Arrow (via AgentAction signature as used by TaskRunner)
    out_a = adapter.call(
        AgentAction("overlay", "overlay_arrow", {"x1": 10, "y1": 20, "x2": 200, "y2": 300, "label": "Drag", "id": "a1"})
    )
    assert out_a.ok
    ev_a, p_a = published[-1]
    assert ev_a == "coaching_overlay_show"
    assert p_a["kind"] == "arrow"
    assert (p_a["x"], p_a["y"], p_a["x2"], p_a["y2"]) == (10, 20, 200, 300)
    assert p_a["color"] == "#FF6B35"
    assert p_a["duration_ms"] == 5000

    # 3. Pointer
    out_p = adapter.call("overlay_pointer", {"x": 500, "y": 400, "label": "Look", "id": "p1"})
    assert out_p.ok
    ev_p, p_p = published[-1]
    assert ev_p == "coaching_overlay_show"
    assert p_p["kind"] == "pointer" and p_p["x"] == 500 and p_p["y"] == 400 and p_p["duration_ms"] == 4000

    # 4. Checklist (supports mixed string & dict items)
    out_l = adapter.call(
        "overlay_checklist",
        {
            "title": "Steps",
            "items": ["Open Settings", {"text": "Choose Dark", "done": True}],
            "text_color": "#EEEEEE",
            "bg_color": "#111111",
        },
    )
    assert out_l.ok
    ev_l, p_l = published[-1]
    assert ev_l == "coaching_overlay_show"
    assert p_l["kind"] == "checklist"
    assert p_l["id"] == "checklist"
    assert p_l["title"] == "Steps"
    assert p_l["x"] == 40 and p_l["y"] == 40
    assert p_l["text_color"] == "#EEEEEE" and p_l["bg_color"] == "#111111"
    assert p_l["items"] == [
        {"label": "Open Settings", "text": "Open Settings", "done": False},
        {"label": "Choose Dark", "text": "Choose Dark", "done": True},
    ]

    # 5. Text
    out_t = adapter.call(
        "overlay_text",
        {"text": "Watch this menu", "x": 100, "y": 150, "text_color": "#123456", "bg_color": "#654321", "opacity": 0.75, "id": "t1"},
    )
    assert out_t.ok
    ev_t, p_t = published[-1]
    assert ev_t == "coaching_overlay_show"
    assert p_t["kind"] == "text" and p_t["text"] == "Watch this menu" and p_t["opacity"] == 0.75
    assert p_t["text_color"] == "#123456" and p_t["bg_color"] == "#654321"


def test_overlay_style_clear_close_and_disabled_gate(monkeypatch):
    bus = FakeBus()
    adapter = OverlayAdapter(bus_publisher=bus)

    out_style = adapter.call(
        "overlay_style",
        {"enabled": True, "text_color": "#FAFAFA", "bg_color": "#010203CC", "opacity": 0.8},
    )
    assert out_style.ok
    assert bus.events[-1] == (
        "coaching_overlay_config",
        {"enabled": True, "text_color": "#FAFAFA", "bg_color": "#010203CC", "opacity": 0.8},
    )

    # Style defaults carry into subsequent text call
    assert adapter.call("overlay_text", {"text": "Styled"}).ok
    assert bus.events[-1][1]["text_color"] == "#FAFAFA"
    assert bus.events[-1][1]["bg_color"] == "#010203CC"

    # Disable via overlay_style -> show tools blocked, clear/style still allowed
    assert adapter.call("overlay_style", {"enabled": False}).ok
    blocked = adapter.call("overlay_circle", {"x": 10, "y": 20})
    assert not blocked.ok and blocked.error == "overlay_disabled"

    assert adapter.call("overlay_clear", {"id": "t1"}).ok
    assert bus.events[-1] == ("coaching_overlay_clear", {"id": "t1"})
    assert adapter.call("overlay_clear", {}).ok
    assert bus.events[-1] == ("coaching_overlay_clear", {})

    adapter.clear()
    adapter.close()
    assert bus.events[-2:] == [("coaching_overlay_clear", {}), ("coaching_overlay_clear", {})]

    # Explicit enabled_fn=False blocks show tools
    gated = OverlayAdapter(bus_publisher=bus, enabled_fn=lambda: False)
    res = gated.call("overlay_pointer", {"x": 1, "y": 2})
    assert not res.ok and res.error == "overlay_disabled"

    # Settings defaults read safely via env fallback
    monkeypatch.setenv("NIKKI_OVERLAY_ENABLED", "false")
    monkeypatch.setenv("NIKKI_OVERLAY_TEXT_COLOR", "#AABBCC")
    monkeypatch.setenv("NIKKI_OVERLAY_BG_COLOR", "#112233")
    env_adapter = OverlayAdapter(bus_publisher=bus)
    assert env_adapter.is_enabled() is False
    monkeypatch.setenv("NIKKI_OVERLAY_ENABLED", "true")
    assert env_adapter.is_enabled() is True
    assert env_adapter.call("overlay_text", {"text": "From env"}).ok
    assert bus.events[-1][1]["text_color"] == "#AABBCC"
    assert bus.events[-1][1]["bg_color"] == "#112233"


@pytest.mark.parametrize("tool,args,expected_error", [
    ("overlay_unknown", {}, "unknown_tool"),
    ("overlay_circle", {"x": -1, "y": 10}, "invalid_coords"),
    ("overlay_circle", {"x": True, "y": 10}, "invalid_coords"),
    ("overlay_circle", {"x": 10, "y": 10001}, "invalid_coords"),
    ("overlay_circle", {"x": 10, "y": 20, "radius": 0}, "invalid_args"),
    ("overlay_circle", {"x": 10, "y": 20, "color": "red"}, "invalid_color"),
    ("overlay_arrow", {"x1": 0, "y1": 0, "x2": -5, "y2": 10}, "invalid_coords"),
    ("overlay_pointer", {"x": "bad", "y": 10}, "invalid_coords"),
    ("overlay_checklist", {"items": []}, "invalid_args"),
    ("overlay_checklist", {"items": [""]}, "invalid_args"),
    ("overlay_checklist", {"items": ["Step 1"], "bg_color": "#12"}, "invalid_color"),
    ("overlay_text", {"text": "   "}, "invalid_args"),
    ("overlay_text", {"text": "ok", "opacity": 1.5}, "invalid_args"),
    ("overlay_text", {"text": "ok", "text_color": "javascript:alert(1)"}, "invalid_color"),
    ("overlay_style", {"enabled": "yes"}, "invalid_args"),
])
def test_overlay_validation_rejects_bad_inputs(tool, args, expected_error):
    published = []
    adapter = OverlayAdapter(bus_publisher=lambda ev, **kw: published.append((ev, kw)))
    out = adapter.call(tool, args)
    assert not out.ok
    assert out.error == expected_error
    assert published == []

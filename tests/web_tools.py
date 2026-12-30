"""The web tools a stand-in browser offers in tests. The approval, checking and
recovery rules cover all of them, while the app itself offers only a few."""
from nikki.agent import tool_registry

INTERNAL = {"browser_close", "browser_inspect", "browser_status", "browser_save_state"}
WEB_SCHEMAS = [
    {"type": "function", "function": {"name": spec.name, "description": spec.name,
                                      "parameters": {"type": "object", "properties": {}}}}
    for spec in tool_registry.SPECS.values() if spec.adapter == "browser" and spec.name not in INTERNAL
]

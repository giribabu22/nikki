import itertools
import json
import os
import sys
import tempfile
from pathlib import Path

os.environ["NIKKI_DATA_DIR"] = tempfile.mkdtemp(prefix="nikki-shortlist-audit-")
os.environ["NIKKI_EMBED_MODEL"] = "off"
os.environ["NIKKI_AGENT_BROWSER"] = "local"
os.environ["NIKKI_DIALOGUE_CLASSIFIER"] = "off"

REPO = Path(sys.argv[1]).resolve()
sys.path.insert(0, str(REPO))

from nikki.core import config

assert Path(config.DATA_DIR).resolve() == Path(os.environ["NIKKI_DATA_DIR"]).resolve(), config.DATA_DIR

from nikki.ai import planner, request_router

cases = [json.loads(line) for line in open(REPO / "tests/fixtures/ai_routing_cases.jsonl", encoding="utf-8")]


def reachable(tool: dict, text: str) -> set[str]:
    fn = tool["function"]
    name = fn["name"]
    props = (fn.get("parameters") or {}).get("properties") or {}
    choices = []
    keys = []
    for key, spec in props.items():
        spec = spec if isinstance(spec, dict) else {}
        keys.append(key)
        if spec.get("enum"):
            choices.append(list(spec["enum"])[:8])
        elif spec.get("type") in ("integer", "number"):
            choices.append([5])
        elif spec.get("type") == "boolean":
            choices.append([True])
        elif spec.get("type") == "array":
            choices.append([[text]])
        else:
            choices.append([text])
    out = set()
    if name in ("run_task", "run_web_task"):
        out.update({"AGENT_TASK", "WEB_GOAL"})
    for combo in itertools.islice(itertools.product(*choices), 64):
        args = dict(zip(keys, combo))
        try:
            intent = request_router.intent_for(name, args)
        except Exception:
            intent = None
        if intent:
            out.add(intent)
    return out


def evaluate(label, full_fn, short_fn):
    total = kept = lost = unmapped = 0
    sizes = []
    losses = []
    for case in cases:
        expect = set(case.get("expect") or [])
        if not expect or expect <= {"chat", "mute"}:
            continue
        text = case["text"]
        full = full_fn(text)
        short = short_fn(text)
        sizes.append((len(full), len(short)))
        full_ok = [t["function"]["name"] for t in full if reachable(t, text) & expect]
        if not full_ok:
            unmapped += 1
            continue
        total += 1
        short_names = {t["function"]["name"] for t in short}
        if short_names & set(full_ok):
            kept += 1
        else:
            lost += 1
            losses.append({"text": text, "expect": sorted(expect), "full_ok": full_ok, "short": sorted(short_names)})
    shrunk = sum(1 for a, b in sizes if b < a)
    print(json.dumps({
        "surface": label, "action_cases_mappable": total, "recall_kept": kept, "recall_lost": lost,
        "unmappable_offline": unmapped, "cases_shortlisted": shrunk, "cases_total": len(sizes),
    }))
    for item in losses:
        print("   LOST", json.dumps(item))


def router_tools(text):
    tools = request_router.route_tools()
    skill = request_router._skill_tool(text, "")
    return tools + [skill] if skill is not None else tools


evaluate(
    "router",
    router_tools,
    lambda text: request_router.shortlist_tools(text, router_tools(text), context=""),
)


def planner_full(text):
    os.environ["NIKKI_PLANNER_SHORTLIST"] = "false"
    try:
        return planner.tool_definitions(text)
    finally:
        os.environ.pop("NIKKI_PLANNER_SHORTLIST", None)


evaluate("planner", planner_full, lambda text: planner.tool_definitions(text))

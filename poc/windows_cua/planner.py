"""Local text planning. The model never receives desktop data or SDK access."""

from __future__ import annotations

import json
import os
import re

from .driver import DriverError
from .plan import APPS, Step, plan


def commands_to_steps(commands: list[str]) -> list[Step]:
    if not isinstance(commands, list) or not 1 <= len(commands) <= 20:
        raise ValueError("Expected 1 to 20 commands.")
    steps = []
    for command in commands:
        if not isinstance(command, str):
            raise ValueError("Each command must be text.")
        steps.extend(plan(command))
    if len(steps) > 20:
        raise ValueError("Split the task into plans of at most 20 steps.")
    return steps


def direct_plan(goal: str) -> list[Step]:
    # Quoted document contents can contain separators.
    if len(goal) > 4000 or goal.count('"') % 2:
        raise ValueError("Use balanced quotes and at most 4000 characters.")
    parts = re.split(r'[;\n](?=(?:[^"]*"[^"]*")*[^"]*$)', goal)
    return commands_to_steps([part.strip() for part in parts])


def local_endpoint():
    from nikki.ai import llm, local_brain, ollama_manager

    if local_brain.enabled() and (local_brain.ready() or local_brain._healthy()):
        return llm._Endpoint(local_brain.base_url(), local_brain.model_id(), "local", True)
    installed = ollama_manager.list_models_detailed()
    preferred = os.getenv("NIKKI_LLM_MODEL", "").strip()
    models = ollama_manager.choose_models([preferred] if preferred else [], installed)
    if not models:
        raise DriverError(
            "No local chat model available. Start Ollama or Nikki's local server, or enter exact commands."
        )
    return llm._Endpoint(ollama_manager.DEFAULT_OLLAMA_URL + "/v1", models[0], "local", True)


def local_plan(goal: str) -> list[Step]:
    from nikki.ai import llm

    if not goal.strip() or len(goal) > 4000:
        raise ValueError("Use a goal of 1 to 4000 characters.")
    endpoint = local_endpoint()
    print("Planning locally with", ascii(endpoint.model), flush=True)
    system = """Translate every part of the user's request to a JSON object containing a commands array.
Keep every requested step in order, including the last instruction. Never add extra actions.
Use only these command forms, replacing example names and values with the user's actual values.
Launch, start, or open an app ALWAYS means "open" followed by its name. Only use focus for switching to an existing app.
list windows | observe desktop | inspect | focus Calculator | open Paint | maximize | minimize | restore
click Seven | double click File | right click File | press ctrl+s | type "Hello" | verify "7"
click 20,40 | move to 30,40 | drag 30,40 to 80,90 | scroll down at 20,40
create folder Meeting Notes | browse https://example.org | fill "Name" with "Demo"
Use "inspect" alone for the current app. Preserve user text and filenames exactly.
Example output for opening Paint, maximizing it, inspecting it and creating folder Drafts:
{"commands":["open Paint","maximize","inspect","create folder Drafts"]}
Example output for saving a new note (keep this as ONE string):
{"commands":["open Notepad and write \\"Hello\\" and save as hello.txt"]}
If unsupported return {"commands":[]}. No comments or numbering.
Allowed launch names are """ + ", ".join(APPS)
    payload = {
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": goal}],
        "temperature": 0,
        "max_tokens": 600,
    }
    if endpoint.base_url.endswith(":11434/v1"):
        payload["response_format"] = {"type": "json_object"}
    # Use a single local endpoint. Nikki's general chat router can fall back to cloud.
    result = llm._complete_message_at(endpoint, payload, 90, "windows_cua_plan")
    if not result:
        raise DriverError("Local planning failed. No steps were dispatched.")
    raw = str(result.get("content") or "").strip()
    raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw)
    try:
        return commands_to_steps(json.loads(raw)["commands"])
    except (ValueError, TypeError, KeyError) as exc:
        raise DriverError(f"Invalid local plan ({exc}). No steps were dispatched.") from exc


def build_plan(goal: str, mode: str) -> list[Step]:
    if mode == "local":
        return local_plan(goal)
    try:
        return direct_plan(goal)
    except ValueError:
        if mode != "auto":
            raise
    return local_plan(goal)

"""Nikki AI Planner and Autonomous Tool Execution (Milestone 6).

Empowers Nikki's optional AI to safely perform actions through the Intent Registry,
schedule follow-up proposals in the agenda, ask open-ended questions, and plan
multi-step assistance while strictly preserving safety tiers (LOW: allowed,
MEDIUM: confirmed first, HIGH: prohibited).
"""
from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Tuple

from nikki.ai import agenda, llm, threads
from nikki.core import debug_log
from nikki.interaction import tts
from nikki.core.intents import ActionResult, REGISTRY, Risk

_MAX_PLANNER_STEPS = 5


# Tools exposed to the OpenAI function calling schema
TOOL_DEFINITIONS = [
    {
        "type": "function",
        "function": {
            "name": "set_reminder",
            "description": "Set a timed reminder for the user (e.g. at a specific time or in N minutes/hours).",
            "parameters": {
                "type": "object",
                "properties": {
                    "text": {"type": "string", "description": "The reminder text and time, e.g. 'interview prep at 9:15am' or 'stretch in 30 minutes'"},
                },
                "required": ["text"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_reminders",
            "description": "List all active pending reminders.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "open_app",
            "description": "Launch an installed desktop application or common utility (e.g. 'code', 'chrome', 'notepad').",
            "parameters": {
                "type": "object",
                "properties": {
                    "app_name": {"type": "string", "description": "Name of the application or folder to open"},
                },
                "required": ["app_name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_weather",
            "description": "Check current weather or forecast for a city or the user's home location.",
            "parameters": {
                "type": "object",
                "properties": {
                    "city": {"type": "string", "description": "City name, or empty for current/home city"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "web_search",
            "description": "Search the web or Google for a query.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Search search query"},
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "play_music",
            "description": "Play a song, artist, or music playlist on YouTube Music.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Song title or artist name"},
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "start_interview",
            "description": "Start a technical mock interview session on a topic (or user's weakest topic).",
            "parameters": {
                "type": "object",
                "properties": {
                    "topic": {"type": "string", "description": "Interview topic such as 'dsa', 'python', 'system design', or 'weakest'"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "remember_fact",
            "description": "Remember a permanent fact about the user (e.g. preferences, name, projects).",
            "parameters": {
                "type": "object",
                "properties": {
                    "fact": {"type": "string", "description": "The fact to remember, e.g. 'I prefer dark mode'"},
                },
                "required": ["fact"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "system_status",
            "description": "Check system metrics including CPU, memory, battery, or disk status.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "focus_mode",
            "description": "Enable or toggle focus mode (Do Not Disturb).",
            "parameters": {
                "type": "object",
                "properties": {
                    "enable": {"type": "boolean", "description": "Whether to turn focus mode on or off"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "ask_user",
            "description": "Ask the user a clarifying or free question (opens a conversation thread so their next input answers).",
            "parameters": {
                "type": "object",
                "properties": {
                    "question": {"type": "string", "description": "The question to ask the user"},
                },
                "required": ["question"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "propose_later",
            "description": "Schedule a proactive follow-up utterance or check-in after a delay.",
            "parameters": {
                "type": "object",
                "properties": {
                    "text": {"type": "string", "description": "Spoken line to propose later"},
                    "delay_seconds": {"type": "number", "description": "Delay in seconds before the proposal becomes ready"},
                    "urgency": {"type": "number", "description": "Urgency from 0.1 to 1.0 (default 0.6)"},
                },
                "required": ["text", "delay_seconds"],
            },
        },
    },
]


@dataclass
class PlanStep:
    tool_name: str
    arguments: dict[str, Any]
    result: Optional[ActionResult] = None
    error: Optional[str] = None


@dataclass
class PlanResult:
    steps: list[PlanStep] = field(default_factory=list)
    final_speech: str = ""
    ok: bool = True


class AIPlanner:
    """Multi-step action planner leveraging LLM tool-calling and the Intent Registry."""

    def __init__(self, state: Any):
        self.state = state

    def execute_tool(self, tool_name: str, args: dict[str, Any]) -> ActionResult:
        """Executes a single tool through the Intent Registry or agenda/thread subsystems."""
        now = time.time()
        journal = getattr(self.state, "journal", None)

        # 1. AI Scheduling and Asking abstractions
        if tool_name == "ask_user":
            q = args.get("question", "")
            if getattr(self.state, "threads", None):
                self.state.threads.open(threads.AI_QUESTION, q, context={"source": "ai_planner"})
            if journal:
                journal.record("action", f"ask_user: {q}", {"intent": "ask_user", "detail": q})
            tts.say(q)  # the question has to be heard for the next tap to answer it
            return ActionResult(intent="ASK_USER", ok=True, speech=q)

        if tool_name == "propose_later":
            text = args.get("text", "")
            delay = float(args.get("delay_seconds", 60.0))
            urgency = float(args.get("urgency", 0.6))
            if getattr(self.state, "agenda", None):
                self.state.agenda.propose(
                    source="ai_planner",
                    text=text,
                    urgency=urgency,
                    ttl_s=max(delay * 3, 300.0),
                    delay_s=delay,
                )
            if journal:
                journal.record("action", f"propose_later: {text}", {"intent": "propose_later", "detail": text})
            return ActionResult(intent="PROPOSE_LATER", ok=True, speech=f"I'll remind you in {int(delay)} seconds.")

        # 2. Map tool to Intent Registry command text
        command_text = self._map_tool_to_command(tool_name, args)
        if not command_text:
            return ActionResult(intent=tool_name, ok=False, speech=f"Unknown tool {tool_name}")

        # Intent lookup to check risk level
        matched = REGISTRY.match(command_text)
        if matched:
            intent, _ = matched
            # Prohibit HIGH risk intents from AI planner outright
            if intent.risk == Risk.HIGH:
                return ActionResult(intent=intent.name, ok=False, speech="This action is restricted.")

            # MEDIUM risk requires confirmation thread
            if intent.risk == Risk.MEDIUM:
                q = f"Should I {intent.description or intent.name.lower().replace('_', ' ')}?"
                if getattr(self.state, "threads", None):
                    self.state.threads.open(threads.CONFIRM, q, context={"pending_intent": intent.name, "text": command_text})
                tts.say(q)
                return ActionResult(intent="CONFIRM_REQUIRED", ok=False, speech=q)

        # Dispatch execution
        res = REGISTRY.dispatch(self.state, command_text, source="ai_planner")
        if res is None:
            # Nothing matched: tell the model it failed rather than letting
            # it believe (and tell the user) the action happened.
            return ActionResult(intent=tool_name, ok=False, speech=f"I couldn't do '{command_text}'.")
        if journal:
            journal.record("action", f"planner {tool_name}: {command_text}",
                           {"intent": f"planner_{tool_name}", "detail": command_text, "ok": res.ok})
        return res

    def _map_tool_to_command(self, tool_name: str, args: dict[str, Any]) -> str:
        """Transforms structured tool arguments into an intent command string."""
        if tool_name == "set_reminder":
            text = args.get("text", "")
            return f"remind me to {text}" if not text.lower().startswith("remind") else text
        elif tool_name == "list_reminders":
            return "reminders"
        elif tool_name == "open_app":
            return f"open {args.get('app_name', '')}"
        elif tool_name == "get_weather":
            city = args.get("city", "")
            return f"weather in {city}" if city else "weather"
        elif tool_name == "web_search":
            return f"search {args.get('query', '')}"
        elif tool_name == "play_music":
            return f"play {args.get('query', '')}"
        elif tool_name == "start_interview":
            topic = args.get("topic", "")
            if topic == "weakest" or not topic:
                return "practise weak topic"
            return f"interview on {topic}"
        elif tool_name == "remember_fact":
            return f"remember that {args.get('fact', '')}"
        elif tool_name == "system_status":
            return "system"
        elif tool_name == "focus_mode":
            return "focus mode"
        return ""

    def plan_and_run(self, user_prompt: str, history: list[dict] | None = None) -> PlanResult:
        """Executes a multi-step planning loop for a user request. `history`
        is ConversationContext.build_history() -- which already ends with
        this utterance when commands.handle recorded it."""
        result = PlanResult()
        if not llm.available():
            # Inert without API key
            return result

        base_url, model, api_key = llm._config()
        context_payload = llm.build_context(self.state)
        system_instruction = (
            f"{llm._SYSTEM_PROMPT} "
            "You can also act through the tools provided when the user wants something done. "
            "Each tool already speaks its own result aloud, so after using tools reply with at most "
            "one short sentence, or nothing. Without tools, just answer in 1-3 spoken sentences. "
            f"Context: {llm._format_context(context_payload)}."
        )

        messages = [{"role": "system", "content": system_instruction}, *(history or [])]
        if not history or history[-1] != {"role": "user", "content": user_prompt}:
            messages.append({"role": "user", "content": user_prompt})

        import requests

        for step_idx in range(_MAX_PLANNER_STEPS):
            try:
                resp = requests.post(
                    f"{base_url}/chat/completions",
                    headers={
                        "Authorization": f"Bearer {api_key}",
                        "Content-Type": "application/json",
                    },
                    json={
                        "model": model,
                        "messages": messages,
                        "tools": TOOL_DEFINITIONS,
                        "tool_choice": "auto",
                        "max_tokens": 150,
                        "temperature": 0.3,
                    },
                    timeout=15,
                )
                resp.raise_for_status()
                data = resp.json()
                choice = data["choices"][0]
                message = choice["message"]

                # If model requested tool calls
                tool_calls = message.get("tool_calls")
                if tool_calls:
                    messages.append(message)
                    for call in tool_calls:
                        fn_name = call["function"]["name"]
                        try:
                            fn_args = json.loads(call["function"]["arguments"])
                        except Exception:
                            fn_args = {}

                        action_res = self.execute_tool(fn_name, fn_args)
                        step = PlanStep(tool_name=fn_name, arguments=fn_args, result=action_res)
                        result.steps.append(step)

                        messages.append({
                            "role": "tool",
                            "tool_call_id": call.get("id", f"call_{step_idx}"),
                            "content": json.dumps({"ok": action_res.ok, "speech": action_res.speech, "intent": action_res.intent}),
                        })
                else:
                    # Final assistant speech
                    content = message.get("content", "").strip()
                    result.final_speech = content
                    break
            except Exception as exc:
                debug_log.log("planner", action="error", error=str(exc))
                result.ok = False
                break

        return result

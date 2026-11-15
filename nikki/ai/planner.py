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
from nikki.automation import ui_automation, ui_policy
from nikki.core import debug_log
from nikki.perception import win32_windows
from nikki.interaction import tts
from nikki.core.intents import ActionResult, REGISTRY, Risk

_MAX_PLANNER_STEPS = 5


# Tools exposed to the OpenAI function calling schema
TOOL_DEFINITIONS = [
    {
        "type": "function",
        "function": {
            "name": "set_reminder",
            "description": "Set a timed reminder for the user (e.g. at a specific time or in N minutes/hours). If referring to a task or event from the ongoing conversation (e.g. 'remind me about that tomorrow', 'remind me to check his concert tickets'), resolve the exact task details into the reminder text.",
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
            "name": "add_note",
            "description": "Save a note to the user's visible Notes list.",
            "parameters": {
                "type": "object",
                "properties": {
                    "text": {"type": "string", "description": "The note text to save"},
                },
                "required": ["text"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "add_todo",
            "description": "Add a task to the user's visible To-Do list.",
            "parameters": {
                "type": "object",
                "properties": {
                    "text": {"type": "string", "description": "The to-do task text"},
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
            "description": "Launch an installed desktop application or common utility (e.g. 'code', 'chrome', 'notepad'). If referring to an app discussed earlier, resolve the app name.",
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
            "description": "Check current weather or forecast for a city or the user's home location. If referring to a place from the conversation, resolve the city name.",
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
            "description": "Search the web or Google for a query. If the user refers to an actor, singer, movie, or topic discussed earlier (e.g. 'look him up', 'search for that movie'), resolve the exact entity name into the query.",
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
            "description": "Play a song, artist, album, soundtrack, or music playlist on YouTube Music. If the user refers to an artist, actor, singer, band, or song discussed earlier in the conversation (e.g. 'play that song', 'play his new song', 'play songs by that singer', 'play the actor we talked about'), resolve the exact artist or song name from the conversation history into the query parameter (never pass unresolved pronouns like 'that song' or 'his song').",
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
            "description": "Start a mock interview session (technical, system design, behavioral or HR) on a topic, or on the user's weakest topic.",
            "parameters": {
                "type": "object",
                "properties": {
                    "topic": {"type": "string", "description": "Interview topic: node.js, nestjs, typescript, react, system design, aws, serverless, postgresql, redis, docker, devops, java, python, leadership, hr, communication, general, or 'weakest'. May include a level (beginner/intermediate/senior/lead) and duration, e.g. 'senior system design 30 minutes'."},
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
            "name": "add_task",
            "description": "Add a task to the to-do list with optional details. Put priority, a time estimate and a due date in the text, e.g. 'write the report, high priority, about an hour, by Friday'.",
            "parameters": {
                "type": "object",
                "properties": {"text": {"type": "string", "description": "The task and any priority, estimate or due date"}},
                "required": ["text"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "plan_today",
            "description": "Build the plan for what is left of today from the calendar, open tasks and the user's working hours, and show it in the Day View.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "set_goal",
            "description": "Record a goal the USER stated. Only call this when they actually said it as their goal.",
            "parameters": {
                "type": "object",
                "properties": {
                    "horizon": {"type": "string", "enum": ["week", "month", "long"], "description": "week, month or long (long-term)"},
                    "goal": {"type": "string", "description": "The goal in the user's words"},
                },
                "required": ["horizon", "goal"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "recommend",
            "description": "Recommend what the user should work on next, with reasons, alternatives and how sure it is.",
            "parameters": {"type": "object", "properties": {}},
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


# M9 (docs/NIKKI_UI_AUTOMATION_PLAN.md): working inside app windows. Offered
# only while NIKKI_UI_AUTOMATION is on. Deliberately no "read" tool: field
# contents never go to the model -- the user can ask Nikki to read aloud.
def _ui_tool_definitions() -> list[dict]:
    apps = ", ".join(sorted(ui_policy.allowed_apps())) or "none"
    app_param = {"type": "string", "description": f"The app, e.g. 'notepad'. Only these work: {apps}"}
    return [
        {
            "type": "function",
            "function": {
                "name": "list_windows",
                "description": "Which of the apps Nikki can work inside are open right now.",
                "parameters": {"type": "object", "properties": {}},
            },
        },
        {
            "type": "function",
            "function": {
                "name": "inspect_window",
                "description": "List the buttons, menus, tabs and fields in an open app window (names and types only).",
                "parameters": {"type": "object", "properties": {"app": app_param}, "required": ["app"]},
            },
        },
        {
            "type": "function",
            "function": {
                "name": "click_control",
                "description": "Click a button, menu item, tab or list item by its name in an app window. "
                               "The user is asked to confirm first. Closing, deleting or discarding is not "
                               "allowed from here -- the user has to ask for that themselves.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "app": app_param,
                        "control": {"type": "string", "description": "The control's name, as inspect_window lists it"},
                    },
                    "required": ["app", "control"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "type_into_control",
                "description": "Type text into an app window's main text area, or a named field. The user is "
                               "asked to confirm first. Refuses fields that already contain text.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "app": app_param,
                        "text": {"type": "string", "description": "The exact text to type"},
                        "control": {"type": "string", "description": "Optional field name; omit for the main text area"},
                    },
                    "required": ["app", "text"],
                },
            },
        },
    ]


def tool_definitions() -> list[dict]:
    """The tools offered to the model this turn."""
    if ui_automation.enabled():
        return TOOL_DEFINITIONS + _ui_tool_definitions()
    return TOOL_DEFINITIONS


def tool_result_content(res: ActionResult) -> dict[str, Any]:
    """What the model sees of a tool's result. Normally its spoken line; an
    intent whose speech may carry private content (a read-back field, a
    Notepad tab name) supplies data["for_model"] instead, and only that is
    sent."""
    content: dict[str, Any] = {"ok": res.ok, "intent": res.intent}
    if "for_model" in res.data:
        content["result"] = res.data["for_model"]
    else:
        content["speech"] = res.speech
    return content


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

    def __init__(self, state: Any, browser: Any = None):
        self.state = state
        self.browser = browser

    def _say(self, text: str) -> None:
        # Through the Orchestrator's speech gateway when the state carries
        # one (BrowserWorker wires this); plain tts.say otherwise -- same
        # fallback respond() uses (nikki/core/intents.py). Pacing-only, no
        # mood: never perform(), these two lines never carried a body action.
        orchestrator = getattr(self.state, "orchestrator", None)
        (orchestrator.say if orchestrator is not None else tts.say)(text)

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
            self._say(q)  # the question has to be heard for the next tap to answer it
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

        if tool_name == "list_windows":
            return self._list_windows()

        # The model may not start a destructive click; the user has to say it.
        if tool_name == "click_control" and ui_policy.is_destructive(str(args.get("control", ""))):
            return ActionResult(intent="UI_CLICK_CONTROL", ok=False,
                                data={"for_model": {"error": "destructive_needs_user",
                                                    "hint": "Ask the user to say this click themselves."}})

        # 2. Map tool to Intent Registry command text
        command_text = self._map_tool_to_command(tool_name, args)
        if not command_text:
            return ActionResult(intent=tool_name, ok=False, speech=f"Unknown tool {tool_name}")

        # Intent lookup to check risk level
        matched = REGISTRY.match(command_text)
        if matched:
            intent, match_info = matched
            # Prohibit HIGH risk intents from AI planner outright
            if intent.risk == Risk.HIGH:
                return ActionResult(intent=intent.name, ok=False, speech="This action is restricted.")

            # MEDIUM risk requires confirmation thread. An intent's own
            # confirm_prompt words it ("Should I click Save in Notepad?");
            # None from it means nothing would happen, so dispatch below
            # runs the handler, which explains.
            if intent.risk == Risk.MEDIUM:
                if intent.confirm_prompt is not None:
                    q = REGISTRY.confirm_question(intent, command_text, match_info)
                else:
                    q = f"Should I {intent.description or intent.name.lower().replace('_', ' ')}?"
                if q is not None:
                    if getattr(self.state, "threads", None):
                        self.state.threads.open(threads.CONFIRM, q, context={
                            "pending_intent": intent.name, "text": command_text, "source": "ai_planner",
                            "match_info": match_info})
                    self._say(q)
                    return ActionResult(intent="CONFIRM_REQUIRED", ok=False, speech=q)

        # Dispatch execution
        res = REGISTRY.dispatch(self.state, command_text, browser=self.browser, source="ai_planner")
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
            q = args.get("query", "").strip()
            if not any(w in q.lower() for w in ("song", "music", "youtube music")):
                return f"play {q} song"
            return f"play {q}"
        elif tool_name == "start_interview":
            topic = args.get("topic", "")
            if topic == "weakest" or not topic:
                return "practise weak topic"
            return f"interview on {topic}"
        elif tool_name == "add_note":
            return f"note this down {args.get('text', '')}"
        elif tool_name == "add_todo":
            return f"add {args.get('text', '')} to my to-do list"
        elif tool_name == "remember_fact":
            return f"remember that {args.get('fact', '')}"
        elif tool_name == "add_task":
            return f"add {args.get('text', '')} to my to-do list"
        elif tool_name == "plan_today":
            return "help me plan today"
        elif tool_name == "set_goal":
            horizon = {"week": "weekly", "month": "monthly"}.get(args.get("horizon"), "long term")
            return f"my {horizon} goal is {args.get('goal', '')}"
        elif tool_name == "recommend":
            return "what should i work on next"
        elif tool_name == "system_status":
            return "system"
        elif tool_name == "focus_mode":
            return "focus mode"
        elif tool_name == "inspect_window":
            return f"what can i click in {args.get('app', '')}"
        elif tool_name == "click_control":
            return f"click {args.get('control', '')} in {args.get('app', '')}"
        elif tool_name == "type_into_control":
            # Quoted, so the text survives the round trip through the
            # command parser even when it contains "into" or "in".
            control, app = args.get("control"), args.get("app", "")
            target = f"the {control} in {app}" if control else app
            return f'type "{args.get("text", "")}" into {target}'
        return ""

    def _list_windows(self) -> ActionResult:
        """Which allowed apps are open and how many windows each -- app names
        only, never window titles (a Notepad title is a file name or the
        first line of a note)."""
        if not ui_automation.enabled():
            return ActionResult(intent="LIST_WINDOWS", ok=False,
                                data={"for_model": {"error": "ui_automation_off"}})
        allowed = ui_policy.allowed_apps()
        counts: dict[str, int] = {}
        for win in win32_windows.list_windows():
            stem = win.process.removesuffix(".exe")
            if stem in allowed:
                counts[stem] = counts.get(stem, 0) + 1
        apps = [{"app": app, "windows": n} for app, n in sorted(counts.items())]
        return ActionResult(intent="LIST_WINDOWS", ok=True, data={"for_model": {"apps": apps}})

    def plan_and_run(self, user_prompt: str, history: list[dict] | None = None) -> PlanResult:
        """Executes a multi-step planning loop for a user request. `history`
        is ConversationContext.build_history() -- which already ends with
        this utterance when commands.handle recorded it."""
        result = PlanResult()
        if not llm.available():
            # Inert without API key
            return result

        context_payload = llm.build_context(self.state, query=user_prompt)
        system_instruction = (
            f"{llm._SYSTEM_PROMPT} "
            "You are Nikki, a warm, lively, and intelligent companion. "
            "You can seamlessly converse AND execute tasks or actions in the middle of any conversation. "
            "CRITICAL: When the user asks to perform an action referring to someone or something discussed in the conversation "
            "(such as 'play that song', 'play his new songs', 'play the actor we talked about', 'remind me about that', "
            "'look that up', 'open it'), always resolve pronouns and contextual references into the exact entities "
            "from the conversation history when calling tools. "
            "After calling tools, provide a natural, warm, context-aware closing sentence acknowledging the action "
            "(e.g. 'Playing A. R. Rahman's latest songs on YouTube Music now!'). "
            "When nothing needs doing or the user is just conversing, talk with them naturally without calling tools. "
            f"Context right now: {llm._format_context(context_payload)}."
        )

        messages = [{"role": "system", "content": system_instruction}, *(history or [])]
        last = history[-1] if history else None
        # endswith: build_history may prefix a turn with "[2 hours later] ".
        if not last or last.get("role") != "user" or not last.get("content", "").endswith(user_prompt):
            messages.append({"role": "user", "content": user_prompt})

        for step_idx in range(_MAX_PLANNER_STEPS):
            # Room for a real answer, and a temperature that still picks
            # tools reliably without sounding flat. Transport, retry and
            # logging are llm's (chat_with_tools).
            message = llm.chat_with_tools(messages, tool_definitions(), max_tokens=300, temperature=0.6)
            if message is None:
                result.ok = False
                break
            try:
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
                            "content": json.dumps(tool_result_content(action_res)),
                        })
                else:
                    # Final assistant speech ("content": null is no speech).
                    result.final_speech = (message.get("content") or "").strip()
                    break
            except Exception as exc:
                debug_log.log("planner", action="error", error=str(exc))
                result.ok = False
                break

        return result

"""The one place voice intents and the planner start, pause, resume, stop
and ask about agent tasks. It checks the browser_agent permission, picks
research or an interactive run, and hooks approvals up to voice and the
dialog the first time a task starts."""
from __future__ import annotations

import logging
import re
import threading
import time
import urllib.parse
from collections import deque
from typing import Any, Optional

from nikki.agent.task_runner import UndoEntry

log = logging.getLogger(__name__)

PERMISSION = "browser_agent"
FILES_PERMISSION = "personal_info"
APPS_PERMISSION = "win_control"
REFUSAL = (
    "Web tasks are switched off. Turn on 'Do web tasks for me' in the Hub's Permissions, then ask me again."
)
FILES_REFUSAL = (
    "File tasks are switched off. Turn on 'Personal info, calendar and memory' in the Hub's Permissions, then ask me again."
)
APPS_REFUSAL = (
    "Desktop app tasks are switched off. Turn on 'Control app windows' in the Hub's Permissions, then ask me again."
)
_RESEARCH_WORDS = re.compile(
    r"\b(research|compare|comparison|find out|look up|look into|what(?:'s| is| are) the (?:price|cost|best)|"
    r"prices?|pricing|reviews?|summari[sz]e|pros and cons|which is (?:better|cheaper)|options for|"
    r"how (?:much|many|old|long|tall|big|far)|what(?:'s| is| are| was| were)|when (?:is|was|were|did|does|do)|"
    r"who (?:is|was|are|were)|where (?:is|was|are|can)|tell me)\b",
    re.IGNORECASE,
)
_ACTION_WORDS = re.compile(
    r"\b(fill|book|buy|order|purchase|sign up|signup|register|submit|apply|download|upload|send|post|"
    r"subscribe|log ?in|sign in|checkout|check out|add to cart|reserve|pay)\b",
    re.IGNORECASE,
)
_WEB_WORDS = re.compile(r"\b(research|compare|browse|website|web ?site|online|web task|look up|find out)\b", re.IGNORECASE)

RUN_TASK_TOOL = {
    "type": "function",
    "function": {
        "name": "run_task",
        "description": (
            "Hand a multi-step job to Nikki's task runner: research or compare things online (prices, hotels, "
            "flights, reviews), act on a site (book, order, shop, add to cart, fill in a form, sign up), "
            "or organize files/apps. Call it once with the user's request as the goal; it runs in the background "
            "and asks the user before anything consequential like paying, submitting, or deleting."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "goal": {"type": "string", "description": "The task in the user's words"},
                "kind": {"type": "string", "enum": ["research", "interactive"]},
            },
            "required": ["goal"],
        },
    },
}
RUN_WEB_TASK_TOOL = RUN_TASK_TOOL

_wired_lock = threading.Lock()
_wired_state: Any = None
_speech_listener: Any = None
_undo_lock = threading.Lock()
_undo_stack: list[UndoEntry] = []
_EARLY_LEAD_CONNECTOR = re.compile(r"^(?:and\s+then|and|then|also|after\s+that)\s+", re.IGNORECASE)
_EARLY_STOP_WORDS = frozenset({"stop", "stop everything", "cancel", "cancel everything", "emergency stop", "abort"})
_EARLY_UNDO_WORDS = frozenset({"undo", "undo that", "revert that", "go back"})


def enabled() -> bool:
    try:
        from nikki.core import permissions

        return bool(permissions.is_granted(PERMISSION))
    except Exception:
        return False


def _perm_granted(name: str) -> bool:
    try:
        from nikki.core import permissions

        return bool(permissions.is_granted(name))
    except Exception:
        return False


def _goal_domain(goal: str) -> str:
    try:
        from nikki.agent import goals

        return goals.parse(goal).domain
    except Exception:
        return "general"


def _check_permission(goal: str, kind: Optional[str] = None) -> tuple[bool, str, str]:
    domain = "apps" if kind in ("nuace", "desktop") else "web" if kind == "research" else _goal_domain(goal)
    if domain == "files":
        return (True, "", "") if _perm_granted(FILES_PERMISSION) else (False, FILES_PERMISSION, FILES_REFUSAL)
    if domain == "apps":
        return (True, "", "") if _perm_granted(APPS_PERMISSION) else (False, APPS_PERMISSION, APPS_REFUSAL)
    if domain == "hybrid":
        if not enabled():
            return False, PERMISSION, REFUSAL
        from nikki.agent import goals

        if goals._APP_TASK_RE.search(goal or "") and not _perm_granted(APPS_PERMISSION):
            return False, APPS_PERMISSION, APPS_REFUSAL
        if goals._FILE_TASK_RE.search(goal or "") and not _perm_granted(FILES_PERMISSION):
            return False, FILES_PERMISSION, FILES_REFUSAL
        return True, "", ""
    return (True, "", "") if enabled() else (False, PERMISSION, REFUSAL)


def task_kind(goal: str) -> str:
    text = goal or ""
    if _goal_domain(text) in ("apps", "files"):
        return "interactive"
    if _RESEARCH_WORDS.search(text) and not _ACTION_WORDS.search(text):
        return "research"
    return "interactive"


def planner_tools(user_query: str = "") -> list[dict]:
    if enabled() or _WEB_WORDS.search(user_query or ""):
        return [RUN_TASK_TOOL]
    domain = _goal_domain(user_query or "")
    if domain == "files" and _perm_granted(FILES_PERMISSION):
        return [RUN_TASK_TOOL]
    if domain == "apps" and _perm_granted(APPS_PERMISSION):
        return [RUN_TASK_TOOL]
    if domain == "hybrid":
        return [RUN_TASK_TOOL]
    return []


def command_text(args: dict) -> str:
    goal = str((args or {}).get("goal") or "").strip()
    kind = str((args or {}).get("kind") or "").strip().lower()
    if kind == "research":
        return f"web research: {goal}"
    if _goal_domain(goal) in ("files", "apps"):
        return f"agent task: {goal}"
    return f"web task: {goal}"


def _runner(create: bool = True) -> Any:
    from nikki.agent import task_runner

    return task_runner.shared() if create else task_runner.peek()


def active_runner() -> Any:
    runner = _runner(create=False)
    return runner if runner is not None and runner.active else None


def _say(text: str) -> None:
    from nikki.interaction import tts

    tts.say(text)


def _publish(state: Any, event: str, **data: Any) -> None:
    bus = getattr(state, "bus", None)
    if bus is not None:
        try:
            bus.publish(event, **data)
        except Exception:
            log.exception("bus publish failed")


def _dialog_presenter(broker: Any) -> Any:
    from nikki.agent import approvals

    try:
        from nikki.ui.ui_agent_approval import presenter
    except Exception:
        return approvals.dialog_presenter(broker)
    return presenter(broker)


def _open_hub(state: Any, page: str, focus: str = "") -> None:
    _publish(state, "open_hub", page=page, focus=focus)
    try:
        from nikki.ui.ui_agent_tasks import request_open_hub
    except Exception:
        return
    try:
        request_open_hub(page, focus)
    except Exception:
        log.exception("could not open the Hub")


def _install_chip(runner: Any, speaker: Any) -> None:
    try:
        from nikki.ui.ui_task_chip import install
    except Exception:
        return
    try:
        install(runner, lambda: speaker.progress)
    except Exception:
        log.exception("could not show the task chip")


def _resolve_state(state: Any = None) -> Any:
    return state if state is not None else _wired_state


def _overlay_enabled() -> bool:
    try:
        from nikki.core import settings

        return settings.get_bool("NIKKI_OVERLAY_ENABLED")
    except Exception:
        return True


def sync_overlay(state: Any, runner: Any) -> None:
    if runner is None:
        return
    if state is not None and hasattr(runner, "set_bus_publisher"):
        runner.set_bus_publisher(lambda ev, **kw: _publish(state, ev, **kw))
    adapters = getattr(runner, "adapters", None)
    if adapters is None:
        return
    if not _overlay_enabled():
        return
    try:
        from nikki.agent.overlay_tools import OverlayAdapter
    except Exception:
        return
    pub = getattr(runner, "_publish_bus", None) or (
        (lambda ev, **kw: _publish(state, ev, **kw)) if state is not None else None
    )
    if "overlay" not in adapters:
        adapters["overlay"] = OverlayAdapter(bus_publisher=pub)
    elif pub is not None:
        ov = adapters["overlay"]
        for attr in ("_bus_publisher", "bus_publisher"):
            if hasattr(ov, attr):
                try:
                    setattr(ov, attr, pub)
                except Exception:
                    pass


def _clear_overlays(state: Any = None, runner: Any = None) -> None:
    if runner is not None:
        ov = (getattr(runner, "adapters", None) or {}).get("overlay")
        if ov is not None and callable(getattr(ov, "clear", None)):
            try:
                ov.clear()
            except Exception:
                log.warning("couldn't clear overlay adapter")
    _publish(_resolve_state(state), "coaching_overlay_clear")


def _visibility_info(goal: str, kind: Optional[str], domain: str) -> tuple[str, str]:
    short = str(goal or "").strip()[:80]
    if kind == "research" or domain == "web":
        return "browser", f"Browser task: {short}"
    if domain in ("apps", "hybrid"):
        return "desktop", f"Desktop task: {short}"
    if domain == "files":
        return "files", f"File task: {short}"
    return "agent", short


def _wire(state: Any, runner: Any) -> None:
    global _wired_state, _speech_listener
    with _wired_lock:
        sync_overlay(state, runner)
        if _wired_state is state and _speech_listener is not None:
            return
        from nikki.agent import approvals
        from nikki.agent.milestones import MilestoneSpeaker

        broker = approvals.shared()
        broker.add_presenter(approvals.voice_presenter(state))
        broker.add_presenter(_dialog_presenter(broker))
        if _speech_listener is not None:
            runner.remove_listener(_speech_listener)
        speaker = MilestoneSpeaker(_say)

        def on_event(event: dict) -> None:
            _publish(state, "agent_task", **event)
            speaker(event)
            if event.get("type") == "finished":
                _task_finished(state, runner)

        runner.add_listener(on_event)
        _speech_listener = on_event
        _wired_state = state
        _install_chip(runner, speaker)


_small_brain_warned = False
SMALL_BRAIN_NOTE = (
    " Heads-up: my small on-device brain often gets lost in multi-step forms."
    " The bigger E4B model (NIKKI_LOCAL_LLM_MODEL=gemma4-e4b) does much better."
)


def small_brain_note(kind: str) -> str:
    global _small_brain_warned
    if kind == "research" or _small_brain_warned:
        return ""
    try:
        from nikki.ai import local_brain

        if local_brain.mode() != "local" or "e2b" not in local_brain.model_id().lower():
            return ""
    except Exception:
        return ""
    _small_brain_warned = True
    return SMALL_BRAIN_NOTE


NO_TOOLS_BRAIN = (
    "I can't do web tasks yet: none of my brains can drive a browser. "
    "Install one that can, like qwen2.5:3b in Ollama, and ask me again."
)


def _brain_can_act() -> bool:
    try:
        from nikki.ai import llm

        return llm.tools_available()
    except Exception:
        return True


def sync_user_browser(runner: Any) -> None:
    from nikki.agent import user_browser

    adapters = getattr(runner, "adapters", None)
    if adapters is None:
        return
    if user_browser.any_enabled() and "user_browser" not in adapters:
        adapters["user_browser"] = user_browser.UserBrowserAdapter()
    elif not user_browser.any_enabled() and "user_browser" in adapters:
        old = adapters.pop("user_browser")
        try:
            old.close()
        except Exception:
            log.warning("couldn't close the user browser bridge")


def _apply_preferences(state: Any, runner: Any, goal: str) -> None:
    setter = getattr(runner, "use_preferences", None)
    if not callable(setter):
        return
    found = None
    resolved = _resolve_state(state)
    if resolved is not None:
        try:
            from nikki.ai import preferences

            found = preferences.for_state(resolved, goal, action=True)
        except Exception:
            log.warning("couldn't read remembered preferences for the task")
            found = None
    setter(found)


def paint_request(text: str) -> bool:
    """Keep a spoken Paint drawing together, including optional tool and save clauses."""
    return bool(re.match(
        r"^(?:(?:hey )?nikki[, ]+)?(?:(?:can|could|would) you )?(?:please )?"
        r"(?:(?:open|launch|start|in|use|draw)\b(?=.*\bpaint\b)(?=.*\bdraw\b)|"
        r"draw\b(?=.*\bpaint\b)|save the existing \w+ in paint\b)",
        text.strip(), re.I))


def start(state: Any, goal: str, kind: Optional[str] = None, urls: Optional[list[str]] = None) -> tuple[bool, str]:
    goal = str(goal or "").strip(" .?!")
    if not goal:
        return False, "What should I do?"
    if kind != "research" and paint_request(goal):
        kind = "nuace"
    ok_perm, focus_perm, refusal = _check_permission(goal, kind)
    if not ok_perm:
        _open_hub(state, "permissions", focus_perm)
        return False, refusal
    if kind == "nuace":
        from nikki.agent.nuace import Blocked
        from nikki.agent.skills.paint import understand
        try:
            understand(goal)
        except Blocked as exc:
            return False, str(exc)
    elif not _brain_can_act():
        return False, NO_TOOLS_BRAIN
    runner = _runner()
    if runner.active:
        return False, f"I'm already working on '{runner.goal}'. Say 'stop the task' first if you want me to switch."
    domain = "apps" if kind in ("nuace", "desktop") else _goal_domain(goal)
    if kind == "desktop":
        kind = "interactive"
    if kind in ("research", "interactive", "nuace"):
        pass
    elif domain in ("files", "apps"):
        kind = "interactive"
    else:
        kind = task_kind(goal)
    sync_user_browser(runner)
    _wire(state, runner)
    _apply_preferences(state, runner, goal)
    try:
        runner.start(goal, task_type=kind, urls=urls) if urls else runner.start(goal, task_type=kind)
    except Exception as exc:
        log.exception("could not start agent task")
        return False, f"I couldn't start that task ({type(exc).__name__})."
    _tag_work(state, runner, goal)
    vis_source, vis_detail = _visibility_info(goal, kind, domain)
    _publish(state, "screen_visibility_changed", live=True, source=vis_source, detail=vis_detail)
    if kind == "nuace":
        return True, "I'll check Paint and ask before each action."
    if kind == "research":
        return True, "On it. I'll look that up in my browser and tell you what I find."
    if domain == "files":
        return True, "On it. I'll handle those files and ask before anything destructive." + small_brain_note(kind)
    if domain == "apps":
        return True, "On it. I'll work with your desktop apps and ask before acting." + small_brain_note(kind)
    if domain == "hybrid":
        return True, "On it. I'll work across the web and your desktop and ask before anything important." + small_brain_note(kind)
    from nikki.agent import user_browser

    if "user_browser" in getattr(runner, "adapters", {}) and user_browser.mentions_own_browser(goal):
        return True, "On it. I'll work in the tab you shared and ask before every click or anything I type."
    return True, "On it. I'll work in my own browser window and ask before anything important." + small_brain_note(kind)


def start_for_api(goal: str, kind: Optional[str] = None, state: Any = None) -> tuple[bool, str, str]:
    ok, msg = start(state, goal, kind)
    runner = _runner(create=False)
    task_id = str(getattr(runner, "task_id", "") or "") if ok and runner is not None else ""
    return ok, msg, task_id


def pause(reason: str = "You paused the task.") -> tuple[bool, str]:
    from nikki.agent import browser_undo

    runner = active_runner()
    if runner is None:
        return False, "I'm not working on a task right now."
    browser_undo.keep_paused()
    if runner.view()["status"] == "paused":
        return True, "It's already paused. Say 'resume the task' when you're ready."
    runner.pause(reason)
    return True, "Paused. Say 'resume the task' when you're ready."


def take_control() -> tuple[bool, str]:
    ok, _ = pause("You took over the browser.")
    if not ok:
        return False, "I'm not working on a task right now."
    return True, "Okay, the browser is yours. Tell me to resume when you're done."


def resume() -> tuple[bool, str]:
    runner = active_runner()
    if runner is None:
        return False, "There's no task to resume."
    if not runner.resume():
        return False, "The task isn't paused."
    return True, "Resuming."


def _tag_work(state: Any, runner: Any, goal: str) -> None:
    task_id = str(getattr(runner, "task_id", "") or "")
    store = getattr(runner, "store", None)
    if not task_id or store is None:
        return
    try:
        from nikki.mind import work_state

        resolved = _resolve_state(state)
        work_state.tag(store, task_id, project=work_state.project_of(resolved, goal),
                       session_id=work_state.session_of(resolved))
    except Exception:
        log.debug("couldn't tag the task with its project", exc_info=True)


def resume_task(task_id: str = "", state: Any = None, confirmed: bool = False) -> tuple[bool, str]:
    runner = _runner()
    store = getattr(runner, "store", None)
    row = store.get_resumable_task(task_id or None) if store is not None and hasattr(store, "get_resumable_task") else None
    if row is not None and str(row.get("task_type") or "") == "work":
        from nikki.mind import work_state

        return work_state.resume_work(store, str(row["id"]))
    if runner.active:
        return False, f"I'm already working on '{runner.goal}'. Say 'stop the task' first if you want me to switch."
    if row is None:
        return False, "There's no interrupted task to resume."
    goal = str(row.get("user_request") or "").strip()
    kind = str(row.get("task_type") or "") or None
    recovered = str(row.get("status") or "") in ("interrupted", "recoverable")
    if recovered and not confirmed:
        from nikki.mind import work_state

        return False, work_state.confirm_question(work_state.from_row(store, row))
    ok_perm, focus_perm, refusal = _check_permission(goal, kind)
    if not ok_perm:
        _open_hub(state, "permissions", focus_perm)
        return False, refusal
    if not _brain_can_act():
        return False, NO_TOOLS_BRAIN
    if recovered:
        from nikki.mind import work_state

        if hasattr(store, "void_open_approvals"):
            store.void_open_approvals(str(row["id"]))
        if str(row.get("status") or "") == "interrupted":
            work_state.accept_unconfirmed(store, str(row["id"]))
    sync_user_browser(runner)
    _wire(state, runner)
    _apply_preferences(state, runner, goal)
    try:
        runner.resume_task(row["id"])
    except Exception as exc:
        log.exception("could not resume agent task")
        return False, f"I couldn't resume that task ({type(exc).__name__})."
    vis_source, _ = _visibility_info(goal, kind, _goal_domain(goal))
    _publish(state, "screen_visibility_changed", live=True, source=vis_source, detail=f"Resumed: {goal[:70]}")
    return True, f"Resuming '{goal}'."


def stop(state: Any = None) -> tuple[bool, str]:
    from nikki.agent import browser_undo

    dropped = browser_undo.cancel()
    runner = active_runner()
    if runner is None:
        return (True, "Okay, I won't go back.") if dropped else (False, "I'm not working on a task right now.")
    runner.cancel()
    _clear_overlays(state, runner)
    _publish(_resolve_state(state), "screen_visibility_changed", live=False, source="agent", detail="Task stopped")
    return True, "Stopping the task."


def _expire_pending(runner: Any) -> int:
    broker = getattr(runner, "broker", None)
    if broker is None:
        return 0
    try:
        rows = broker.store.pending_approvals()
    except Exception:
        return 0
    from nikki.agent.approvals import Outcome

    for row in rows:
        try:
            broker.cancel(row["id"], Outcome.CANCELLED)
        except Exception:
            log.warning("couldn't cancel approval %s", row.get("id"))
    return len(rows)


def _close_browser_later(runner: Any) -> bool:
    browser = (getattr(runner, "adapters", None) or {}).get("browser")
    if browser is None or not hasattr(browser, "close"):
        return False
    link = getattr(browser, "_link", None)
    if link is not None and getattr(link, "status", "connected") != "connected":
        return False

    def run() -> None:
        try:
            runner.join(5.0)
        except Exception:
            pass
        try:
            browser.close()
        except Exception:
            log.warning("couldn't close the agent browser on stop")

    threading.Thread(target=run, name="nikki-stop-browser", daemon=True).start()
    return True


def restart_browser_helper() -> bool:
    runner = _runner(create=False)
    if runner is None or runner.active:
        return False
    return _close_browser_later(runner)


def stop_everything(state: Any = None, via: str = "unknown") -> tuple[bool, str]:
    if isinstance(state, str) and via == "unknown":
        via = state
        state = None
    target_state = _resolve_state(state)
    runner = _runner(create=False)
    with _queue_lock:
        _queue.clear()
    from nikki.agent import browser_undo, everyday

    browser_undo.cancel()
    steps_stopped = everyday.cancel()
    cancelled = bool(runner is not None and runner.active and runner.cancel()) or steps_stopped
    expired = _expire_pending(runner) if runner is not None else 0
    if runner is not None:
        _close_browser_later(runner)
    _clear_overlays(target_state, runner)
    _publish(target_state, "kill_switch_triggered", via=via)
    _publish(target_state, "screen_visibility_changed", live=False, source="stop_everything", detail=f"Stopped via {via}")
    from nikki.core import audit

    audit.record("control", "stop_everything", actor=via, risk="low", outcome="stopped",
                 detail=f"task={'cancelled' if cancelled else 'none'} approvals={expired}")
    if not cancelled and not expired:
        return True, "Nothing was running."
    parts = ["Stopped everything"]
    if expired:
        parts.append(f"and cancelled {expired} question{'s' if expired != 1 else ''} waiting for your OK")
    return True, " ".join(parts) + "."


def status_line() -> str:
    from nikki.agent import everyday

    steps = everyday.status_line()
    if steps:
        return steps
    runner = _runner(create=False)
    if runner is None or runner.task_id is None:
        return "I'm not working on any web task."
    view = runner.view()
    status = view["status"] or "starting"
    goal = view["goal"]
    if status == "waiting_approval":
        return f"I'm waiting for your OK on '{goal}': {view['reason']}"
    if status == "paused":
        return f"'{goal}' is paused. {view['reason']}".strip()
    if status in ("completed", "failed", "cancelled"):
        from nikki.agent.milestones import for_speech

        return f"My last task, '{goal}', is {status}. {for_speech(view.get('summary') or '') or view['reason']}".strip()
    last = view["steps"][-1]["summary"] if view["steps"] else "getting started"
    return f"I'm working on '{goal}', step {view['step_count']} of {view['budget']}: {last}"


FOLLOW_UP_WINDOW_S = 15 * 60
_finished_at: dict[str, float] = {}
_QUEUE_LIMIT = 3
_queue: deque = deque(maxlen=_QUEUE_LIMIT)
_queue_lock = threading.Lock()


def _task_finished(state: Any, runner: Any) -> None:
    if runner.task_id:
        _finished_at[runner.task_id] = time.monotonic()
    _clear_overlays(state, runner)
    with _queue_lock:
        if not _queue:
            _publish(state, "screen_visibility_changed", live=False, source="agent", detail="Task finished")
            return
        goal, kind = _queue.popleft()
    threading.Thread(target=_start_queued, args=(state, runner, goal, kind), daemon=True,
                     name="agent-next-task").start()


def _start_queued(state: Any, runner: Any, goal: str, kind: Optional[str]) -> None:
    thread = getattr(runner, "_thread", None)
    if thread is not None and thread is not threading.current_thread():
        thread.join(timeout=60)
    ok, speech = start(state, goal, kind)
    _say(f"Next, {goal}. {speech}" if ok else speech)


def clear_queue() -> tuple[bool, str]:
    with _queue_lock:
        dropped = len(_queue)
        _queue.clear()
    if not dropped:
        return False, "Nothing was lined up."
    return True, f"Cleared {dropped} task{'s' if dropped != 1 else ''} that were lined up."


def queued_goals() -> list[str]:
    with _queue_lock:
        return [goal for goal, _kind in _queue]


def recent_runner() -> Any:
    runner = _runner(create=False)
    if runner is None or runner.task_id is None:
        return None
    if runner.active:
        return runner
    done = _finished_at.get(runner.task_id)
    if done is None or time.monotonic() - done > FOLLOW_UP_WINDOW_S:
        return None
    return runner


def _host(url: str) -> str:
    host = (urllib.parse.urlsplit(url).hostname or "").lower()
    return host[4:] if host.startswith("www.") else host


def links_line(links: list[dict]) -> str:
    if not links:
        return "I don't have any links from the last search."
    parts = [f"{i}. {link.get('title') or _host(link['url'])}" for i, link in enumerate(links[:6], start=1)]
    return "From the last search: " + "; ".join(parts) + "."


def open_link(state: Any, which: Any) -> tuple[bool, str]:
    runner = recent_runner()
    if runner is None:
        return False, "I don't have a recent search to pick a link from. Ask me to research something first."
    if runner.active:
        return False, f"I'm still working on '{runner.goal}'. Ask me again when it's done, or say 'stop the task'."
    links = list(getattr(runner, "links", None) or [])
    if not links:
        return False, "My last task didn't leave any links to open."
    if which == "other":
        picked = [link for link in links if not link.get("tried")]
        if not picked:
            return False, "I've already read every link I found. Ask me to research it again for new ones."
        urls = [link["url"] for link in picked[:3]]
    else:
        index = int(which)
        if not -len(links) <= index < len(links):
            return False, f"I only found {len(links)} links. {links_line(links)}"
        urls = [links[index]["url"]]
    goal = runner.goal
    ok, speech = start(state, goal, "research", urls=urls)
    if not ok:
        return False, speech
    where = _host(urls[0]) if len(urls) == 1 else f"{len(urls)} more pages"
    return True, f"Opening {where} for '{goal}'. I'll tell you what it says."


def steer(text: str, state: Any = None, *, mode: str = "append") -> tuple[bool, str]:
    runner = active_runner()
    if runner is None:
        return False, "I'm not working on a task right now."
    steer_mode = "redirect" if str(mode or "").strip().lower() == "redirect" else "append"
    try:
        accepted = bool(runner.steer(text, mode=steer_mode))
    except TypeError:
        accepted = bool(runner.steer(text))
    if not accepted:
        return False, "I couldn't pass that on to the task."
    return True, ("Okay, redirecting the task now." if steer_mode == "redirect" else "Okay, doing that next.")


def forget_recent() -> None:
    runner = _runner(create=False)
    if runner is not None and not runner.active:
        runner.task_id, runner.goal, runner.summary, runner.reason = None, "", "", ""
        runner.sources, runner.links, runner.steps, runner.plan_steps, runner.undo_stack = [], [], [], [], []
        _finished_at.clear()
    with _undo_lock:
        _undo_stack.clear()


def push_undo(entry: UndoEntry) -> None:
    with _undo_lock:
        _undo_stack.append(entry)
        if len(_undo_stack) > 50:
            del _undo_stack[:-50]


def _ask_browser_undo(state: Any, runner: Any, entry: UndoEntry) -> str:
    from nikki.agent import browser_undo, gateway
    from nikki.core import audit

    def keep() -> None:
        (runner.push_undo if hasattr(runner, "push_undo") else push_undo)(entry)

    def settled(result: browser_undo.UndoResult) -> None:
        if not result.attempted:
            keep()
        audit.record("control", "undo_last", actor="user", risk="low", outcome=result.outcome,
                     detail=f"browser:{entry.tool}")
        _publish(state, "agent_undo", kind="browser", ok=result.ok, message=result.message)

    adapter = (getattr(runner, "adapters", None) or {}).get(str((entry.args or {}).get("adapter") or "browser"))
    if adapter is None or not callable(getattr(adapter, "call", None)):
        return browser_undo.FAILED
    tool = "mybrowser_back" if getattr(adapter, "name", "") == "user_browser" else "browser_back"
    denial = gateway.tool_denial(tool)
    if denial is not None:
        settled(browser_undo.UndoResult(False, denial.reason, "refused"))
        return denial.reason
    reply = browser_undo.ask(runner, adapter, tool, settled, _say)
    if reply == browser_undo.WAITING:
        keep()
    return reply


def undo_last(state: Any = None) -> tuple[bool, str]:
    from nikki.agent import browser_undo, files
    from nikki.core import audit

    if browser_undo.waiting():
        return False, browser_undo.WAITING
    target_state = _resolve_state(state)
    runner = recent_runner() or _runner(create=False)
    entry: Optional[UndoEntry] = None

    if runner is not None and getattr(runner, "undo_stack", None):
        entry = runner.pop_undo() if hasattr(runner, "pop_undo") else runner.undo_stack.pop()
    else:
        with _undo_lock:
            if _undo_stack:
                entry = _undo_stack.pop()

    if entry is None:
        if files.undo_history():
            ok, msg = files.undo_last()
            audit.record("control", "undo_last", actor="user", risk="low", outcome="undone" if ok else "failed", detail="file_history")
            _publish(target_state, "agent_undo", kind="file", ok=ok, message=msg)
            return ok, msg
        return False, "Nothing recent to undo."

    if not entry.reversible:
        msg = entry.description or f"The last action ({entry.tool}) can't be undone automatically."
        return False, msg

    if entry.kind == "file":
        ok, msg = files.undo_last()
        audit.record("control", "undo_last", actor="user", risk="low", outcome="undone" if ok else "failed", detail=f"file:{entry.tool}")
        _publish(target_state, "agent_undo", kind="file", ok=ok, message=msg)
        return ok, msg

    if entry.kind == "browser":
        return False, _ask_browser_undo(target_state, runner, entry)

    if entry.kind == "desktop":
        if entry.tool not in ("app_type", "app_send_keys"):
            return False, f"The last action ({entry.tool}) can't be undone automatically."
        target = str(entry.window or "").strip()
        if not target:
            return False, "I don't know which window to undo in."
        from nikki.agent import apps
        from nikki.agent.browser_session import AgentError

        try:
            res = apps.app_hotkey(target, ["ctrl", "z"])
        except AgentError as exc:
            return False, exc.message
        except Exception as exc:
            return False, f"Couldn't undo in {target} ({type(exc).__name__})."
        ok = bool(res.get("sent") or res.get("verified"))
        msg = f"Undid the last edit in {target}." if ok else f"Couldn't undo in {target}."
        audit.record("control", "undo_last", actor="user", risk="low", outcome="undone" if ok else "failed", detail=f"desktop:{target}")
        _publish(target_state, "agent_undo", kind="desktop", ok=ok, message=msg)
        return ok, msg

    return False, f"I don't know how to undo {entry.tool}."


def prewarm(state: Any = None) -> None:
    try:
        runner = _runner(create=True)
        sync_user_browser(runner)
        if state is not None:
            _wire(state, runner)
        else:
            sync_overlay(None, runner)
        from nikki.agent import policy_file

        policy_file.load()
    except Exception:
        log.debug("control.prewarm skipped an optional step", exc_info=True)


def early_start_or_append(
    state: Any,
    clause: str,
    *,
    finalize: bool = False,
    source: str = "voice",
) -> tuple[bool, str]:
    raw = str(clause or "").strip(" .?!")
    runner = active_runner()
    if not raw:
        if finalize and runner is not None:
            return True, ""
        return False, "What should I do?"

    low = raw.lower()
    if low in _EARLY_STOP_WORDS:
        return stop_everything(state, via=source)
    if low in _EARLY_UNDO_WORDS and runner is not None:
        return undo_last(state)

    if runner is not None:
        cleaned = _EARLY_LEAD_CONNECTOR.sub("", raw).strip(" .?!") or raw
        ok, msg = steer(cleaned, state=state, mode="append")
        if ok:
            _publish(state, "early_clause", clause=cleaned, mode="append", finalize=finalize, source=source)
        return ok, msg

    if not finalize and len(raw.split()) < 2:
        return False, ""

    ok, msg = start(state, raw)
    if ok:
        _publish(state, "early_clause", clause=raw, mode="start", finalize=finalize, source=source)
    return ok, msg


def go_back(state: Any) -> tuple[bool, str]:
    runner = recent_runner()
    if runner is None:
        return False, "I don't have a recent web task to go back in."
    if runner.active:
        return steer("Go back to the previous page.")
    if getattr(runner, "task_type", "") == "research":
        return open_link(state, "other")
    return start(state, "Go back to the previous page in your browser and tell me what it shows", "interactive")


def research_next(state: Any, goal: str, mode: str = "after") -> tuple[bool, str]:
    goal = str(goal or "").strip(" .?!")
    if not goal:
        return False, "What should I look into next?"
    runner = active_runner()
    if runner is None:
        return start(state, goal)
    if mode == "instead":
        with _queue_lock:
            _queue.clear()
            _queue.append((goal, None))
        runner.cancel()
        return True, f"Okay, I'll drop '{runner.goal}' and look into {goal} instead."
    with _queue_lock:
        if len(_queue) >= _QUEUE_LIMIT:
            waiting = "; ".join(g for g, _kind in _queue)
            return False, (f"I already have {_QUEUE_LIMIT} tasks waiting ({waiting}). "
                           "Let one finish, or ask me to clear the queue, before adding another.")
        _queue.append((goal, None))
        place = len(_queue)
    ahead = "next" if place == 1 else f"after {place - 1} other task{'s' if place > 2 else ''}"
    return True, f"Got it. I'll do '{goal}' {ahead}, once '{runner.goal}' is finished."


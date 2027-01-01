from __future__ import annotations

import logging
import re
import time
from dataclasses import replace
from typing import Any, Callable, Mapping, Optional

from nikki.agent import app_planner, app_surface, app_work, canvas
from nikki.agent.agent_common import AgentError
from nikki.agent.gateway import GatewayResult, Step
from nikki.agent.mouse_motion import MouseOverrideError
from nikki.agent.schemas import PlanStep, TaskStatus, ToolOutcome, Verdict
from nikki.core.app_log import step_log, step_log_enabled

log = logging.getLogger(__name__)

ASKED = "asked"
MAX_ROUNDS = 12
MAX_MISSES = 3
LINE_SHARE = 0.9
SETTLE_MS = 1200
_MOVED_ON = frozenset({"opened", "closed", "switched"})
_SIZES = {"small": 0.18, "medium": 0.3, "big": 0.5}
_ASPECT = {"tree": 0.75, "cloud": 1.8, "flower": 0.6, "mountain": 1.7, "rectangle": 1.6, "oval": 1.5, "line": 2.0}
_FIRST_COLOUR_RE = re.compile(r"^(?:colou?r 1\b|(?:foreground|primary) colou?r)", re.IGNORECASE)
_NEW_PAGE_RE = re.compile(r"^(?:add )?(?:a )?new (?:tab|document|file|note|page)$|^blank document$", re.IGNORECASE)
_SAME_PAGE_RE = re.compile(
    r"\b(?:this|that|these|existing|current|same|here|it|them|there|my (?:note|file|document|list)|below|end of|top of|add|append|"
    r"continue|replace|change|fix|correct|rewrite|translate|delete|remove|select)\b", re.IGNORECASE)
_LEAD_RE = re.compile(
    r"^(?:(?:ok(?:ay)?|now|then|and|so|hey|please|nikki|yes|can you|could you|would you|will you|i want you to|just)[,\s]+)*",
    re.IGNORECASE)
_OPEN_RE = re.compile(
    r"^(?:open|launch|start|run|bring up|switch to|use|(?:go|switch|get) back to|return to|go to)\s+(?:up\s+)?(?:the |my |a )?(?P<rest>.+)$",
    re.IGNORECASE)
_PLACE_RE = re.compile(r"\b(?:in|into|inside|using|with|on|to|from)\s+(?:the |my |this |that )?(?P<rest>.+)$", re.IGNORECASE)
_NEW_WINDOW_RE = re.compile(r"\b(?:new|another|second) (?:window|one)\b", re.IGNORECASE)
_ANSWERS = {
    "save": re.compile(r"\b(?:save|export|name it|call it|download|send|submit|apply)\b", re.IGNORECASE),
    "destructive": re.compile(
        r"\b(?:delete|discard|don'?t save|do not save|without saving|replace|overwrite|remove|clear|erase|reset|uninstall)\b", re.IGNORECASE),
    "permission": re.compile(r"\b(?:allow|install|accept|agree|enable|approve|grant|trust)\b", re.IGNORECASE),
}


class _End(Exception):
    def __init__(self, status: TaskStatus, text: str, verdict: str = "") -> None:
        super().__init__(text)
        self.status, self.text, self.verdict = status, text, verdict


class _LookAgain(Exception):
    pass


def known_app(name: str) -> str:
    from nikki.agent.session_tracker import _APP_ALIASES
    from nikki.automation import app_launcher

    key = app_launcher.canonical_name(name)
    if not key:
        return ""
    if key in app_launcher.SYSTEM_APPS or key in app_launcher.ALIASES.values() or key in _APP_ALIASES:
        return key
    return key if len(key) > 2 and key in app_launcher._get_index() else ""


def _starts(text: str) -> list[str]:
    words = re.findall(r"[^\s,;.!?]+", text.split(",")[0])[:5]
    return [" ".join(words[:n]) for n in range(len(words), 0, -1)]


def window_named(rows: list[dict], name: str) -> Optional[dict]:
    from nikki.agent.session_tracker import normalize_app

    wanted = normalize_app(name)[0]
    for row in rows:
        if wanted and wanted in (normalize_app(app_surface.stem(row))[0], normalize_app(app_surface.app_name(row))[0]):
            return row
    return None


def app_in(request: str, rows: list[dict]) -> tuple[str, bool, str]:
    text = _LEAD_RE.sub("", " ".join(str(request or "").split()))
    opening = _OPEN_RE.match(text)
    spots = [(opening.group("rest"), True)] if opening else []
    spots += [(m.group("rest"), False) for m in _places(text)]
    for rest, opens in spots:
        for name in _starts(rest):
            plain = re.sub(r"\s+(?:app|application|program|software|window)$", "", name, flags=re.IGNORECASE)
            if window_named(rows, plain) is not None or known_app(plain):
                return plain, opens, rest[len(name):].strip(" ,.!?") if opens else text
    return "", False, text


def _places(text: str) -> list[re.Match]:
    out, start = [], 0
    while True:
        found = _PLACE_RE.search(text, start)
        if found is None:
            return out
        out.append(found)
        start = found.start("rest")


def joined(parts: list[str]) -> str:
    return parts[0] if len(parts) == 1 else f"{', '.join(parts[:-1])} and {parts[-1]}" if parts else ""


class AppWorker:
    def __init__(self, runner: Any, adapter: Any, policy: Any, trusted: set[str], started: float,
                 ask: Optional[Callable[..., Optional[str]]] = None) -> None:
        self.runner, self.adapter, self.policy, self.trusted, self.started = runner, adapter, policy, trusted, started
        self.request = str(runner.goal or "").strip()
        self.model = ask
        self.window: dict[str, Any] = {}
        self.app = ""
        self.done: list[str] = []
        self.said: list[str] = []
        self.painted: list[tuple[str, str]] = []
        self.unsure: list[str] = []
        self.answer = ""
        self.problem = ""
        self.misses = 0
        self.changes = 0
        self.typed = False
        self.drawing = False
        self.general = False
        self.second = False
        self.asked = ""
        self.earlier: list[str] = []
        self.marks: list[dict[str, Any]] = []
        self.failed: dict[str, int] = {}
        self.kept: Optional[app_work.Work] = None

    def _ask(self, messages: list, **options: Any) -> Optional[str]:
        t0 = time.monotonic()
        try:
            return (self.model or app_planner._ask_model)(messages, **options)
        finally:
            spent = (time.monotonic() - t0) * 1000.0
            self.runner._trace_llm_calls += 1
            self.runner._trace_llm_ms += spent

    def run(self) -> None:
        runner = self.runner
        try:
            self.adapter.begin_task()
            self._work()
            raise _End(TaskStatus.FAILED, self._so_far("I couldn't finish that."))
        except _End as end:
            pass_end = end
        except AgentError as exc:
            pass_end = _End(TaskStatus.FAILED, app_surface.problem_words(exc.code, exc.message))
        self._remember(pass_end)
        good = pass_end.status == TaskStatus.COMPLETED
        runner._complete_plan_on_finish(good, pass_end.text)
        runner._save_plan("apps", "finished" if good else pass_end.verdict or "stopped", [], "")
        if good:
            runner._set(TaskStatus.VERIFYING)
        runner._finish(pass_end.status, pass_end.text, pass_end.verdict or None)

    def _remember(self, end: _End) -> None:
        if not self.window:
            return
        from nikki.agent import session_tracker

        hwnd, pid = int(self.window.get("hwnd") or 0), int(self.window.get("pid") or 0)
        kept = self.kept
        app_work.remember(app_work.Work(
            app=self.app, hwnd=hwnd, pid=pid, request=self.request, asked=end.text if end.verdict == ASKED else "",
            did="; ".join(self.said[-6:]), state=end.verdict or end.status.value,
            changes=self.changes if self.changes else (kept.changes if kept else 0),
            typed=self.typed or bool(kept and kept.typed), drawing=self.drawing, marks=tuple(self.marks[-12:]),
        ))
        try:
            session_tracker.shared().record_window(
                self.app, hwnd=hwnd, pid=pid, title=str(self.window.get("title") or ""),
                process=str(self.window.get("process") or ""), task=self.request[:80], action="app_work",
                step="; ".join(self.said[-3:])[:80])
        except Exception:
            log.exception("could not note the app session")

    def _so_far(self, reason: str) -> str:
        done = self._summary()
        return f"{reason} So far: {done}" if done else reason

    def _check_in(self) -> None:
        runner = self.runner
        if runner._cancel.is_set():
            raise _End(TaskStatus.CANCELLED, "You stopped the task.")
        if runner._pause.is_set() and not runner._wait_while_paused():
            raise _End(TaskStatus.CANCELLED, "You stopped the task.")
        if runner.clock() - self.started - runner._paused_total > runner.time_cap_s:
            raise _End(TaskStatus.FAILED, self._so_far(f"That took longer than {int(runner.time_cap_s // 60)} minutes, so I stopped."))
        if runner.step_count >= runner.budget:
            raise _End(TaskStatus.FAILED, self._so_far(f"I ran out of steps ({runner.budget})."))
        if runner._steer:
            with runner._lock:
                said = str(runner._steer.popleft())
                redirect = bool(runner._steer_redirect.popleft()) if runner._steer_redirect else False
            self.request = said if redirect else f"{self.request}. {said}"
            self.second, self.problem = False, ""
            raise _LookAgain()

    def _work(self) -> None:
        self.runner._set(TaskStatus.RUNNING)
        entered = False
        for _ in range(MAX_ROUNDS):
            try:
                self._check_in()
                if not entered:
                    self._enter()
                    entered = True
                look = self._look()
                node = None if self.general or look.in_the_way() else canvas.canvas_node(look)
                if node is not None and self._draw(look, node):
                    continue
                self._screen(look)
            except _LookAgain:
                continue
        raise _End(TaskStatus.FAILED, self._so_far("I couldn't get that finished in this app."))

    def _enter(self) -> None:
        driver = self._driver()
        rows = [r for r in self.adapter._open_windows(driver)]
        name, opens, rest = app_in(self.request, rows)
        found = window_named(rows, name) if name and not _NEW_WINDOW_RE.search(self.request) else None
        kept = app_work.current()
        if kept is not None and (not name or (found is not None and app_surface.app_name(found) == kept.app)):
            same = next((r for r in rows if (r.get("hwnd"), r.get("pid")) == (kept.hwnd, kept.pid)), None)
            found = same or found
        if name and found is None:
            self._open(name)
        else:
            if found is None:
                found = next((r for r in rows if r.get("is_foreground")), None) or next(
                    (r for r in rows if not r.get("is_minimized")), None)
            if found is None:
                raise _End(TaskStatus.FAILED, "I don't see an open app to do that in.")
            self._use(found)
            self._to_front()
        if opens and not rest and self.done:
            raise _End(TaskStatus.COMPLETED, f"{self.app} is open.", self._verdict())
        if opens and not rest:
            raise _End(TaskStatus.COMPLETED, f"{self.app} is in front.", self._verdict())

    def _driver(self) -> Any:
        from nikki.agent.drivers import get_driver

        return get_driver()

    def _use(self, window: Mapping[str, Any]) -> None:
        from nikki.agent import window_guard

        status = window_guard.classify_window(
            {"title": str(window.get("title") or ""), "process": app_surface.stem(window)}, block_private=True)
        if status.blocked:
            raise _End(TaskStatus.FAILED, status.reason or "That window is off limits for me.")
        self.window, self.app = dict(window), app_surface.app_name(window)
        if step_log_enabled():
            step_log(
                f"app_worker._use: app={self.app!r} hwnd={window.get('hwnd')} "
                f"pid={window.get('pid')} title={window.get('title')!r}"
            )
        self.adapter.use_window(int(window.get("hwnd") or 0), int(window.get("pid") or 0))
        kept = app_work.of_window(int(window.get("hwnd") or 0), int(window.get("pid") or 0))
        self.kept = kept
        self.marks = list(kept.marks) if kept is not None else []
        if kept is not None and kept.age() <= app_work.FRESH_S:
            self.asked = kept.asked if kept.age() <= app_work.QUESTION_S else ""
            if kept.request and kept.request != self.request:
                self.earlier = [f'the user said "{kept.request[:120]}"'] + ([f"you {kept.did[:200]}"] if kept.did else [])

    def _open(self, name: str) -> None:
        result = self._send("app_open", {"app": name}, {"app": name})
        data = result.outcome.data if result.outcome is not None else {}
        if result.outcome is None or not result.outcome.ok or not data.get("hwnd"):
            raise _End(TaskStatus.FAILED, f"I couldn't open {name}.")
        rows = self.adapter._open_windows(self._driver())
        found = next((r for r in rows if r.get("hwnd") == data.get("hwnd")), None)
        self._use(found or {"hwnd": data["hwnd"], "pid": data.get("pid"), "title": data.get("window"), "process": name})
        self._note(f"opened {self.app}", result)

    def _to_front(self) -> None:
        row = self._row()
        if row.get("is_foreground") and not row.get("is_minimized"):
            return
        result = self._send("app_focus", {"app": str(row["hwnd"])}, {"app": self.app})
        if result.verification is None or result.verification.verdict == Verdict.FAILED:
            raise _End(TaskStatus.FAILED, f"I couldn't bring {self.app} to the front.")
        self._settled(result)

    def _row(self) -> dict[str, Any]:
        rows = self.adapter._open_windows(self._driver())
        found = next((r for r in rows if r.get("hwnd") == self.window.get("hwnd")), None)
        if found is None:
            app_work.forget(int(self.window.get("hwnd") or 0))
            raise _End(TaskStatus.FAILED if not self.done else TaskStatus.COMPLETED,
                       self._summary() or f"{self.app or 'That app'} isn't open any more.", self._verdict() if self.done else "")
        self.window = dict(found)
        return self.window

    def _look(self) -> app_surface.Look:
        look = self.adapter.look(str(self.window["hwnd"]), settle_ms=SETTLE_MS)
        self.window.update({k: v for k, v in look.window.items() if v is not None})
        if look.hidden_dialog:
            raise _End(TaskStatus.FAILED, self._so_far(f"{self.app} is showing a private window that I leave to you."))
        # Tier 2 fallback: when UIA exposes very few interactive controls on a non-dialog screen,
        # pull read-only text spans via Rust WinRT OCR (0 MB extra model RAM, password-guarded).
        interactive = sum(
            1 for n in look.nodes
            if n.get("role") in ("btn", "edit", "combo", "link", "chk", "rad", "tab", "menu", "item")
        )
        if step_log_enabled():
            step_log(
                f"app_worker._look: app={self.app!r} hwnd={look.hwnd} "
                f"nodes={len(look.nodes)} interactive={interactive} dialog={bool(look.in_the_way())}"
            )
        if interactive <= 3 and not look.in_the_way():
            driver = self._driver()
            ocr_fn = getattr(driver, "ocr_window", None)
            if callable(ocr_fn):
                try:
                    ocr = ocr_fn(
                        str(look.hwnd),
                        expected_hwnd=look.hwnd or None,
                        expected_pid=look.pid or None,
                        max_chars=1200,
                    )
                    raw_lines = (ocr or {}).get("lines") if isinstance(ocr, Mapping) else None
                    if isinstance(raw_lines, list):
                        look.ocr_lines = [dict(line) for line in raw_lines[:40] if isinstance(line, Mapping)]
                except Exception:
                    pass
        return look

    def _send(self, tool: str, args: dict[str, Any], shown: Mapping[str, Any],
              observe: Optional[Callable[[ToolOutcome], None]] = None, support: bool = False) -> GatewayResult:
        from nikki.agent.task_runner import _ONCE_SAFE_TOOLS, _mouse_override_pause_s

        runner, policy, ask = self.runner, self.policy, ""
        self._check_in()
        runner.step_count += 1
        if tool in _ONCE_SAFE_TOOLS and policy.desktop_needs_approval and getattr(policy, "ask_once_per_task", True):
            policy = replace(policy, desktop_needs_approval=False, click_needs_approval=False, fill_needs_approval=False)
            if not runner._task_safe_grant_approved:
                ask = (f"Allow Nikki to run safe actions for '{self.request[:80]}' "
                       "(saving, closing, deleting, paying, and submitting still ask)?")

        def seen(_owner: Any, _action: Any, outcome: ToolOutcome) -> None:
            if observe is not None and outcome.ok:
                observe(outcome)

        try:
            result = runner._dispatch(tool, args, policy, self.trusted, seen, ask=ask)
        except MouseOverrideError as exc:
            if not runner._wait_for_mouse_override(exc, _mouse_override_pause_s()):
                raise _End(TaskStatus.CANCELLED, "You stopped the task.") from exc
            raise _LookAgain() from exc
        if ask and result.step == Step.EXECUTED and result.decision is not None and result.decision.reason == ask:
            runner._task_safe_grant_approved = True
        self._stop_if_refused(result, tool, shown)
        if result.step == Step.EXECUTED:
            words = str(result.outcome.data.get("evidence") or result.receipt.summary or "")
            runner._record_step(tool, dict(shown), words, result.decision.action_class.value,
                                result.verification.verdict.value, result.receipt)
            runner._save_plan("apps", tool, [], "")
        return result

    def _stop_if_refused(self, result: GatewayResult, tool: str, shown: Mapping[str, Any]) -> None:
        step, runner = result.step, self.runner
        if step in (Step.REFUSED, Step.BLOCKED):
            reason = result.reason or "I'm not allowed to do that."
            runner._record_step(tool, dict(shown), f"Not allowed: {reason}", result.decision.action_class.value, None)
            raise _End(TaskStatus.FAILED, self._so_far(reason))
        if step in (Step.REJECTED, Step.ALREADY_REJECTED):
            runner._record_step(tool, dict(shown), "You said no.", result.decision.action_class.value, None)
            raise _End(TaskStatus.CANCELLED, "You said no, so I stopped there.")
        if step == Step.CANCELLED:
            raise _End(TaskStatus.CANCELLED, "You stopped the task.")
        if step == Step.NO_ANSWER:
            raise _End(TaskStatus.CANCELLED, "You didn't answer my question, so I stopped there.")
        if step == Step.UNAVAILABLE:
            raise _End(TaskStatus.FAILED, self._so_far(result.reason or "I can't do that here."))
        if step in (Step.PAUSED, Step.PAUSED_BEFORE_APPROVAL, Step.CHANGED):
            raise _LookAgain()

    def _settled(self, result: GatewayResult, note: str = "seen") -> None:
        if result.event_id and result.verification is not None and result.verification.verdict == Verdict.UNCERTAIN:
            self.runner.store.review_event(result.event_id, note)

    def _note(self, words: str, result: Optional[GatewayResult], sure: Optional[bool] = None) -> None:
        self.done.append(words)
        self.said.append(words)
        if sure is None:
            sure = result is not None and result.verification is not None and result.verification.verdict == Verdict.VERIFIED
        if not sure:
            self.unsure.append(words)
        self._settled(result) if result is not None else None
        self.misses = 0

    def _verdict(self) -> str:
        return Verdict.UNCERTAIN.value if self.unsure else Verdict.VERIFIED.value

    def _missed(self, what: str, why: str) -> None:
        self.problem = f"{what} did not work: {why}"
        self.misses += 1
        self.failed[what] = self.failed.get(what, 0) + 1
        if self.misses >= MAX_MISSES or self.failed[what] >= 2:
            raise _End(TaskStatus.FAILED, self._so_far(why[:1].upper() + why[1:]))
        raise _LookAgain()

    def _summary(self) -> str:
        parts = []
        if self.painted:
            groups: dict[str, list[str]] = {}
            for part, colour in dict(self.painted).items():
                groups.setdefault(colour, []).append(part)
            words = [f"{'the ' if not re.match(r'the ', p[0]) else ''}{joined(p)} {colour}" for colour, p in groups.items()]
            parts.append(f"coloured {joined(words)}")
        parts += [s for s in self.said if not s.startswith("coloured the ")]
        short = parts if len(parts) <= 4 else [*parts[:2], f"did {len(parts) - 3} more steps", parts[-1]]
        return f"I {joined(short)}." if short else ""

    def _finish(self, look: Optional[app_surface.Look] = None) -> None:
        if not self.answer and app_planner.is_question(self.request) and not self.drawing:
            fresh = self._look()
            self.answer = app_planner.answer_from_screen(self.request, fresh, done=self.done, ask=self._ask)
        if self.answer:
            if step_log_enabled():
                step_log(f"app_worker._finish: answer changes={self.changes} verdict={self._verdict()}")
            raise _End(TaskStatus.COMPLETED, self.answer, self._verdict())
        if not self.done:
            if step_log_enabled():
                step_log(f"app_worker._finish: failed_nothing_done problem={self.problem!r}")
            raise _End(TaskStatus.FAILED, self.problem and f"I couldn't do that: {self.problem}." or (
                f"I didn't find anything to do for that in {self.app}."))
        if re.search(r"\b(?:draw|sketch)\b", self.request, re.IGNORECASE) and self.changes == 0:
            if step_log_enabled():
                step_log(
                    f"app_worker._finish: refused_false_verified request={self.request!r} "
                    f"done={self.done!r} changes=0"
                )
            raise _End(TaskStatus.FAILED, self._so_far("I couldn't actually draw anything on the canvas."))
        if step_log_enabled():
            step_log(
                f"app_worker._finish: completed changes={self.changes} verdict={self._verdict()} "
                f"summary={self._summary()!r}"
            )
        raise _End(TaskStatus.COMPLETED, self._summary(), self._verdict())

    def _plan_shown(self, steps: list[dict[str, Any]]) -> list[PlanStep]:
        runner = self.runner
        rows = [PlanStep(id=f"app_{len(runner.plan_steps) + i + 1}", brief=step_words(s), adapter="windows") for i, s in enumerate(steps)]
        for old in runner.plan_steps:
            if old.status in ("pending", "in_progress"):
                old.status = "skipped"
        runner.plan_steps.extend(rows)
        runner._save_plan("apps", "planned", [], "")
        return rows

    def _screen(self, look: app_surface.Look) -> None:
        self._answer_dialog(look)
        first = not self.done
        plan = None
        if first or self.done == [f"opened {self.app}"]:
            fresh_sum = bool(self.kept and self.kept.state == Verdict.VERIFIED.value and app_planner.sum_in(self.kept.request))
            plan = app_planner.keypad_plan(self.request, look, fresh_sum)
            if plan is not None and not self.answer:
                self._run_steps(plan.steps, look)
                self.answer = app_planner.answer_from_screen(self.request, self._look(), done=self.done, ask=self._ask)
                self._finish()
            plan = app_planner.quick_plan(self.request, look) if first else None
        if plan is None:
            rows = self.adapter._open_windows(self._driver())
            plan = app_planner.plan_screen(
                self.request, look, done=self.done, asked=self.asked, earlier=self.earlier, problem=self.problem,
                windows=app_planner.names_from(rows, look.hwnd), ask=self._ask)
        if plan is None:
            if self.misses or self.done:
                raise _End(TaskStatus.FAILED, self._so_far("I couldn't work out the next step."))
            self._missed("planning", "I couldn't work out what to do on this screen")
        self.problem = ""
        if step_log_enabled():
            step_log(
                f"app_worker._screen: app={self.app!r} steps={[(s.get('do'), s.get('app') or s.get('on_name') or s.get('on')) for s in plan.steps]} "
                f"then={plan.then!r}"
            )
        if not plan.steps:
            self._finish(look)
        self._run_steps(plan.steps, look)
        if plan.then == "look":
            return
        fresh = self._look()
        unfinished = bool(fresh.in_the_way()) or app_planner.parts_of(self.request) > len(self.done)
        if unfinished and not self.second and not self.answer:
            self.second = True
            return
        self._finish(fresh)

    def _run_steps(self, steps: list[dict[str, Any]], look: app_surface.Look) -> None:
        for step, row in zip(steps, self._plan_shown(steps)):
            row.status = "in_progress"
            moved = self._do(step, look)
            row.status = "done"
            if moved and step is not steps[-1]:
                raise _LookAgain()

    def _answer_dialog(self, look: app_surface.Look) -> None:
        from nikki.agent.dialog_guard import detect_dialog

        front = next((s for s in look.in_the_way() if s.get("kind") == "dialog"), None)
        if front is None:
            return
        nodes = [n for n in look.nodes if n.get("surface") == front.get("hwnd")]
        buttons = [n for n in nodes if n.get("role") == "btn" and n.get("is_enabled") is not False and n.get("name")]
        found = detect_dialog({
            "window": {"title": str(front.get("title") or "dialog"), "is_modal": True},
            "elements": [{"name": n.get("name"), "automation_id": n.get("automation_id"), "control_type": "Button", "enabled": True}
                         for n in buttons]})
        kind = str(found.get("kind") or "")
        if kind == "security":
            raise _End(TaskStatus.FAILED, self._so_far(f"{self.app} is asking about something private. Please answer that yourself."))
        if kind not in ("save", "destructive", "permission", "payment") or self.asked:
            return
        wanted = _ANSWERS.get(kind)
        if wanted is not None and wanted.search(self.request):
            return
        words = " ".join(str(n.get("name") or "") for n in nodes if n.get("role") == "text")
        words = " ".join(app_surface.ui_policy.scrub_text(words, look.title).split())[:160] or str(front.get("title") or "")
        names = [str(n["name"]).replace("&", "") for n in buttons if str(n["name"]).strip().lower() != "close"][:4]
        choices = f"{', '.join(names[:-1])} or {names[-1]}" if len(names) > 1 else names[0] if names else "yes or no"
        raise _End(TaskStatus.CANCELLED, f"{self.app} asks: {words.rstrip('.')}. Should I choose {choices}?", ASKED)

    def _do(self, step: dict[str, Any], look: app_surface.Look) -> bool:
        do, hwnd = step["do"], str(self.window["hwnd"])
        name = str(step.get("on_name") or step.get("on") or "").strip()
        shown: dict[str, Any] = {"window": self.app}
        if do == "tell":
            self.answer = step["text"] if app_planner.told_from_screen(step["text"], look) else ""
            if not self.answer:
                self.answer = app_planner.answer_from_screen(self.request, look, done=self.done, ask=self._ask)
            return False
        if do == "ask":
            raise _End(TaskStatus.CANCELLED, step["text"], ASKED)
        if do == "stop":
            raise _End(TaskStatus.FAILED, self._so_far(step["text"]))
        if do == "open":
            return self._go_to(step["app"])
        if do == "window":
            return self._arrange(step["way"])
        if do == "undo":
            return self._undo(look, 1)
        if do == "keys":
            return self._act("app_hotkey", {"window": hwnd, "keys": step["keys"]}, {**shown, "keys": step["keys"]},
                             f"pressed {step['keys']}", look)
        if do == "scroll":
            return self._act("app_scroll", {"window": hwnd, "direction": step["way"], "steps": 5},
                             {**shown, "direction": step["way"]}, f"scrolled {step['way']}", look)
        shown["control"] = name
        args: dict[str, Any] = {"window": hwnd, "control": step["on"]}
        if do == "click":
            if step.get("how"):
                args["how"] = shown["how"] = step["how"]
            said = {"double": "opened", "open": "opened", "right": "right-clicked"}.get(step.get("how") or "", "clicked")
            return self._act("app_click", args, shown, f"{said} {name}", look)
        if do == "set":
            return self._act("app_set", {**args, "value": step["value"]}, {**shown, "value": step["value"]},
                             f"set {name} to {step['value']}", look)
        if do == "drag":
            to = str(step.get("to_name") or step["to"])
            return self._act("app_drag", {**args, "to": step["to"]}, {**shown, "to": to}, f"dragged {name} to {to}", look)
        text = step.get("text", "")
        if do == "compose":
            text = app_planner.compose(step["about"], self.request, ask=(lambda m: self._ask(m, max_tokens=900, shape=None, timeout=60.0))
                                       if self.model else None)
            if not text:
                raise _End(TaskStatus.FAILED, self._so_far("I couldn't write that text just now."))
            if step.get("add"):
                text = f"\n{text}"
        said = f"wrote {text.strip()!r}" if len(text) <= 40 else f"wrote {len(text.split())} words"
        said += f" in {name}" if name and str(step.get("on_role") or "") not in ("doc",) else ""
        if not step["on"]:
            return self._act("app_send_keys", {"window": hwnd, "text": text}, {**shown, "text": text}, said, look)
        node = look.by_id.get(step["on"], {})
        if step.get("on_role") == "doc" and node.get("has_value") and not self.typed and not (self.kept and self.kept.typed):
            if not _SAME_PAGE_RE.search(self.request) and self._new_page(look):
                return True
        moved = self._act(
            "app_type", {**args, "text": text, "replace": not step.get("add"), **({"submit": True} if step.get("enter") else {})},
            {**shown, "text": text}, said, look)
        self.typed = True
        self.changes += 1
        return moved

    def _new_page(self, look: app_surface.Look) -> bool:
        for label, node in app_surface.labels(look, "new tab", 200).items():
            if _NEW_PAGE_RE.match(app_planner._plain_name(label)) and app_planner.can("click", node):
                self._act("app_click", {"window": str(self.window["hwnd"]), "control": str(node["id"])},
                          {"window": self.app, "control": label}, "started a new page", look)
                self.typed = True
                return True
        raise _End(TaskStatus.CANCELLED, f"There's already something written in {self.app}. Should I add to it?", ASKED)

    def _go_to(self, name: str) -> bool:
        rows = self.adapter._open_windows(self._driver())
        found = window_named(rows, name)
        if found is None:
            self._open(name)
        elif found.get("hwnd") != self.window.get("hwnd"):
            self._use(found)
            self._to_front()
            self._note(f"went to {self.app}", None, True)
        self.general = False
        return True

    def _arrange(self, way: str) -> bool:
        hwnd = str(self.window["hwnd"])
        if way == "close":
            result = self._send("app_close", {"app": hwnd}, {"app": self.app})
            self._note(f"closed {self.app}", result)
            return True
        args = {"app": hwnd, "action": "snap", "side": way} if way in ("left", "right") else {"app": hwnd, "action": way}
        result = self._send("window_manage", args, {**args, "app": self.app})
        words = f"moved {self.app} to the {way}" if way in ("left", "right") else (
            {"maximize": "maximized", "minimize": "minimized", "restore": "restored"}[way] + f" {self.app}")
        self._note(words, result)
        return True

    def _act(self, tool: str, args: dict[str, Any], shown: Mapping[str, Any], said: str, look: app_surface.Look,
             support: bool = False) -> bool:
        args = {**args, "step": self.runner.step_count + 1} if tool.startswith("app_") else args
        result = self._send(tool, args, shown)
        if step_log_enabled():
            step_log(
                f"app_worker._act: tool={tool} said={said!r} step={result.step.value} "
                f"verdict={result.verification.verdict.value if result.verification else None}"
            )
        if result.step == Step.ELEMENT_MISSING:
            self._missed(said, app_surface.sentence(result.inspected.for_model if result.inspected else result.reason))
        outcome, verdict = result.outcome, result.verification.verdict
        if verdict == Verdict.FAILED:
            self._missed(said, app_surface.sentence(outcome.for_model or result.receipt.summary))
        effect = str(outcome.data.get("effect") or "")
        if verdict == Verdict.UNCERTAIN:
            self._settled(result, "looked again")
            if support:
                return False
            fresh = self._look()
            if fresh.shape() == look.shape() and tool != "app_hotkey":
                self._missed(said, f"I {said}, but nothing changed")
            self._note(said, None, fresh.shape() != look.shape())
            return True
        if not support:
            self._note(said, result)
        return effect in _MOVED_ON or tool == "app_hotkey"

    def _undo(self, look: app_surface.Look, times: int) -> bool:
        button = canvas.tool(look, "undo")
        for _ in range(max(1, min(times, 20))):
            if button is not None:
                self._act("app_click", {"window": str(self.window["hwnd"]), "control": str(button["id"])},
                          {"window": self.app, "control": "Undo"}, "pressed Undo", look, support=times > 1)
            else:
                self._act("app_hotkey", {"window": str(self.window["hwnd"]), "keys": "ctrl+z"},
                          {"window": self.app, "keys": "ctrl+z"}, "pressed Undo", look)
        return True

    def _draw(self, look: app_surface.Look, node: Mapping[str, Any]) -> bool:
        from nikki.agent.app_canvas import Easel

        easel = Easel(self, look, node)
        if not easel.ready():
            return False
        self.drawing = True
        plan = app_planner.plan_drawing(self.request, easel.areas, easel.swatches, app=self.app, done=self.done,
                                        asked=self.asked, ask=self._ask)
        if step_log_enabled():
            step_log(
                f"app_worker._draw: app={self.app!r} areas={len(easel.areas)} "
                f"swatches={len(easel.swatches)} plan={plan.steps if plan else None!r}"
            )
        if plan is None:
            raise _End(TaskStatus.FAILED, self._so_far("I couldn't work out how to do that on the drawing."))
        if not plan.steps:
            self._finish(look)
        for i, (step, row) in enumerate(zip(plan.steps, self._plan_shown(plan.steps))):
            row.status = "in_progress"
            if step["do"] == "app":
                self.general = True
                self.drawing = False
                row.status = "skipped"
                return i > 0
            if step["do"] == "ask":
                raise _End(TaskStatus.CANCELLED, step["text"], ASKED)
            if step["do"] == "stop":
                raise _End(TaskStatus.FAILED, self._so_far(step["text"]))
            getattr(easel, step["do"])(step)
            row.status = "done"
        wanted = app_planner.parts_of(self.request)
        if wanted > len(plan.steps) and not self.second and not app_planner.colours_only(self.request):
            self.second = True
            return True
        self._finish()
        return True


def step_words(step: Mapping[str, Any]) -> str:
    name = str(step.get("on_name") or step.get("on") or "").strip()
    do = step["do"]
    return {
        "click": f"Click {name}", "type": f"Type into {name or 'the window'}", "compose": f"Write about {step.get('about')}",
        "set": f"Set {name} to {step.get('value')}", "keys": f"Press {step.get('keys')}", "scroll": f"Scroll {step.get('way')}",
        "drag": f"Drag {name} to {step.get('to_name') or step.get('to')}", "open": f"Go to {step.get('app')}",
        "window": f"{str(step.get('way') or '').title()} the window", "undo": "Undo", "tell": "Tell you the answer",
        "ask": "Ask you", "stop": "Stop", "fill": f"Colour the {step.get('part')} {step.get('colour')}",
        "draw": f"Draw a {step.get('what')}", "write": "Write on the drawing", "app": "Use the app's menus",
    }.get(do, do)[:120]

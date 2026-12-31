"""FastAPI application and background loopback server for Nikki (B1)."""
from __future__ import annotations

import asyncio
import inspect
import json
import logging
import math
import os
import queue
import socket
import threading
import time
import weakref
from collections import deque
from typing import Any, Callable, Mapping, Optional

import anyio

from fastapi import Depends, FastAPI, HTTPException, Query, WebSocket, WebSocketDisconnect
from fastapi.responses import StreamingResponse
from fastapi.security import HTTPAuthorizationCredentials
from pydantic import BaseModel

from nikki.api.auth import load_or_create_token, make_verifier

log = logging.getLogger(__name__)

_FALSE_ENV = frozenset({"0", "false", "no", "off"})
DEFAULT_LOCAL_API_HOST = "127.0.0.1"
DEFAULT_LOCAL_API_PORT = 8765
FORWARDED_BUS_EVENTS = (
    "coaching_overlay_show",
    "coaching_overlay_clear",
    "coaching_overlay_config",
    "sensitive_window",
    "mouse_override",
    "screen_visibility_changed",
    "kill_switch_triggered",
)


def _accepts_kwarg(fn: Any, kwarg: str) -> bool:
    try:
        sig = inspect.signature(fn)
    except (TypeError, ValueError):
        return False
    return kwarg in sig.parameters or any(
        p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values()
    )


def _normalize_cursor_speed(raw_speed: Any) -> Optional[str]:
    if raw_speed is None or isinstance(raw_speed, bool):
        return None
    if isinstance(raw_speed, str):
        low = raw_speed.strip().lower()
        if low in ("slow", "normal", "fast"):
            return low
        try:
            num = float(low)
        except ValueError:
            return None
    elif isinstance(raw_speed, (int, float)):
        num = float(raw_speed)
    else:
        return None
    if not math.isfinite(num) or num < 0.1 or num > 5.0:
        return None
    return f"{num:g}"


def local_api_enabled() -> bool:
    raw = os.environ.get("NIKKI_LOCAL_API", "true").strip().lower()
    return raw not in _FALSE_ENV


def local_api_port(default: int = DEFAULT_LOCAL_API_PORT) -> int:
    raw = os.environ.get("NIKKI_LOCAL_API_PORT", "").strip()
    if not raw:
        return default
    try:
        port = int(raw)
    except ValueError:
        return default
    return port if 0 <= port <= 65535 else default


class TaskCreateRequest(BaseModel):
    goal: str
    kind: Optional[str] = None


class ApprovalDecisionRequest(BaseModel):
    approve: bool


class ChatRequest(BaseModel):
    text: str


def _default_store() -> Any:
    from nikki.agent import store

    return store.shared()


def _default_runner() -> Any:
    from nikki.agent import task_runner

    return task_runner.peek()


def _default_audit() -> Any:
    from nikki.core import audit

    return audit.log()


def _lifecycle_health(snapshot_getter: Optional[Callable[[], Any]] = None) -> dict[str, Any]:
    try:
        from nikki.core.lifecycle import health_summary

        return health_summary(snapshot_getter)
    except Exception as exc:
        log.debug("lifecycle summary unavailable (%s)", type(exc).__name__)
        return {
            "available": False,
            "overall": "unknown",
            "counts": {"total": 0, "running": 0, "degraded": 0, "failed": 0},
            "degraded": [],
            "failed": [],
        }


def create_app(
    *,
    token: Optional[str] = None,
    store_getter: Callable[[], Any] = _default_store,
    runner_getter: Callable[[], Any] = _default_runner,
    broker_getter: Optional[Callable[[], Any]] = None,
    audit_getter: Callable[[], Any] = _default_audit,
    control: Any = None,
    chat_handler: Optional[Callable[[str], str | dict[str, Any]]] = None,
    memory_getter: Optional[Callable[[], Any]] = None,
    health_getter: Optional[Callable[[], dict]] = None,
    lifecycle_getter: Optional[Callable[[], Any]] = None,
    thumbnail_getter: Optional[Callable[[], Optional[str]]] = None,
    bus_getter: Optional[Callable[[], Any]] = None,
) -> FastAPI:
    expected_token = token or load_or_create_token()
    verifier = make_verifier(expected_token)
    auth_dep = Depends(verifier)
    if control is None:
        from nikki.agent import control as control_mod

        control = control_mod

    app = FastAPI(title="Nikki Local API", version="1.0.0")
    app.state.token = expected_token
    subscribers: list[queue.Queue] = []
    sub_lock = threading.Lock()
    attached_runner_refs: list[weakref.ref] = []
    attached_runner_ids: set[int] = set()
    attached_broker_refs: list[weakref.ref] = []
    attached_broker_ids: set[int] = set()
    attached_bus_refs: list[weakref.ref] = []
    attached_bus_ids: set[int] = set()
    recent_approvals: deque[tuple[str, str]] = deque(maxlen=64)

    def _enqueue(event: dict) -> None:
        with sub_lock:
            targets = list(subscribers)
        for q in targets:
            try:
                q.put_nowait(event)
            except queue.Full:
                try:
                    q.get_nowait()
                except queue.Empty:
                    pass
                try:
                    q.put_nowait(event)
                except queue.Full:
                    pass

    def _publish(event: dict) -> None:
        if not isinstance(event, dict):
            return
        ev_type = event.get("type")
        if ev_type in ("approval", "approval_closed") and event.get("approval_id"):
            dedup_key = (str(ev_type), str(event["approval_id"]))
            with sub_lock:
                if dedup_key in recent_approvals:
                    return
                recent_approvals.append(dedup_key)
        _enqueue(dict(event))

    def _mark_attached(obj: Any, refs: list[weakref.ref], ids: set[int]) -> bool:
        # Prune dead weakrefs while checking if obj is already registered.
        alive: list[weakref.ref] = []
        already = False
        for ref in refs:
            target = ref()
            if target is not None:
                alive.append(ref)
                if target is obj:
                    already = True
        refs[:] = alive
        if already or id(obj) in ids:
            return False
        try:
            refs.append(weakref.ref(obj))
        except TypeError:
            ids.add(id(obj))
        return True

    def _ensure_runner_listener() -> Any:
        runner = runner_getter()
        if runner is None:
            return None
        add_listener = getattr(runner, "add_listener", None)
        if not callable(add_listener):
            return runner
        with sub_lock:
            should_attach = _mark_attached(runner, attached_runner_refs, attached_runner_ids)
        if should_attach:
            add_listener(_publish)
        return runner

    def _broker() -> Any:
        if broker_getter is not None:
            return broker_getter()
        if store_getter is not _default_store:
            return None
        try:
            from nikki.agent import approvals

            return approvals.shared()
        except Exception as _nikki_exc:
            from nikki.core.app_log import report_error as _nikki_report_error
            _nikki_report_error("api.app:240", _nikki_exc)
            return None

    def _ensure_broker_listener() -> Any:
        broker = _broker()
        if broker is None:
            return None
        add_presenter = getattr(broker, "add_presenter", None)
        add_listener = getattr(broker, "add_listener", None)
        if not callable(add_presenter) and not callable(add_listener):
            return broker
        with sub_lock:
            should_attach = _mark_attached(broker, attached_broker_refs, attached_broker_ids)
        if should_attach:
            if callable(add_presenter):
                def _on_approval_req(req: Any) -> None:
                    _publish({
                        "type": "approval",
                        "task_id": getattr(req, "task_id", ""),
                        "approval_id": getattr(req, "approval_id", ""),
                        "action_id": getattr(req, "action_id", ""),
                        "summary": getattr(req, "summary", ""),
                        "site": getattr(req, "site", ""),
                        "expires_at": getattr(req, "expires_at", None),
                        "details": dict(getattr(req, "details", {}) or {}),
                    })

                add_presenter(_on_approval_req)
            if callable(add_listener):
                def _on_approval_done(approval_id: str, outcome: Any) -> None:
                    _publish({
                        "type": "approval_closed",
                        "approval_id": str(approval_id),
                        "outcome": getattr(outcome, "value", str(outcome)),
                    })

                add_listener(_on_approval_done)
        return broker

    def _attach_bus(bus: Any) -> bool:
        if bus is None:
            return False
        subscribe = getattr(bus, "subscribe", None)
        if not callable(subscribe):
            return False
        with sub_lock:
            should_attach = _mark_attached(bus, attached_bus_refs, attached_bus_ids)
        if not should_attach:
            return False
        app.state.bus = bus
        app.state._bus_forwards_overlay = True
        for ev_name in FORWARDED_BUS_EVENTS:
            def _on_bus_event(*args: Any, _ev: str = ev_name, **kwargs: Any) -> None:
                ev_data: dict[str, Any] = {}
                if args and isinstance(args[0], Mapping):
                    ev_data.update(args[0])
                ev_data.update(kwargs)
                ev_data["type"] = _ev
                _publish(ev_data)

            try:
                subscribe(ev_name, _on_bus_event)
            except Exception:
                log.warning("failed subscribing bus event %s", ev_name)
        try:
            subscribe("agent_task", lambda *_a, **_kw: _ensure_listeners())
        except Exception as _nikki_exc:
            from nikki.core.app_log import report_error as _nikki_report_error
            _nikki_report_error("api.app:306", _nikki_exc)
        return True

    def _ensure_bus_listener() -> Any:
        bus = bus_getter() if bus_getter is not None else getattr(app.state, "bus", None)
        if bus is None:
            bus = getattr(getattr(control, "_wired_state", None), "bus", None)
        if bus is not None:
            _attach_bus(bus)
        return bus

    def _ensure_listeners() -> None:
        _ensure_runner_listener()
        _ensure_broker_listener()
        _ensure_bus_listener()

    _ensure_listeners()
    app.state.publish_event = _publish
    app.state.ensure_listeners = _ensure_listeners
    app.state.attach_bus = _attach_bus

    def _attach_chat_handler(handler: Optional[Callable[[str], str | dict[str, Any]]]) -> None:
        app.state.chat_handler = handler

    app.state.chat_handler = None
    app.state.attach_chat_handler = _attach_chat_handler

    def _get_memory() -> Any:
        mem = memory_getter() if memory_getter is not None else None
        if mem is None:
            from nikki.ai.semantic_memory import SemanticMemoryStore

            mem = SemanticMemoryStore()
        return mem

    def _extract_ws_token(websocket: WebSocket) -> Optional[str]:
        auth_header = websocket.headers.get("authorization") or ""
        parts = auth_header.split(None, 1)
        if len(parts) == 2 and parts[0].lower() == "bearer":
            cand = parts[1].strip()
            if cand:
                return cand
        q_tok = websocket.query_params.get("token")
        if q_tok and q_tok.strip():
            return q_tok.strip()
        return None

    def _decide_approval(approval_id: str, approved: bool) -> str:
        broker = _ensure_broker_listener()
        if broker is None:
            return "unavailable"
        getter = getattr(getattr(broker, "store", None), "get_approval", None)
        row = getter(approval_id) if callable(getter) else None
        tier = str((row or {}).get("tier") or "").strip().lower()
        if approved and tier == "forbidden":
            return "stale"
        if approved and tier == "high":
            return "local_required"
        if bool(broker.decide(approval_id, approved, "api")):
            return "decided"
        getter = getattr(getattr(broker, "store", None), "get_approval", None)
        try:
            exists = callable(getter) and getter(approval_id) is not None
        except Exception:
            exists = False
        return "stale" if exists else "missing"

    def _personal_info_allowed() -> bool:
        try:
            from nikki.core import permissions

            return permissions.is_granted("personal_info") is True
        except Exception as _nikki_exc:
            from nikki.core.app_log import report_error as _nikki_report_error
            _nikki_report_error("api.app:379", _nikki_exc)
            return False

    def _require_personal_info() -> None:
        if not _personal_info_allowed():
            from nikki.agent.gateway import permission_speech

            raise HTTPException(status_code=403, detail=permission_speech("personal_info"))

    def _handle_ws_command(raw: str, state_flags: dict[str, Any]) -> Optional[dict]:
        try:
            payload = json.loads(raw)
        except Exception as _nikki_exc:
            from nikki.core.app_log import report_error as _nikki_report_error
            _nikki_report_error("api.app:391", _nikki_exc)
            return {"type": "error", "ok": False, "message": "Invalid JSON"}
        if not isinstance(payload, dict):
            return {"type": "error", "ok": False, "message": "Command must be a JSON object"}

        cmd = str(
            payload.get("command")
            or payload.get("action")
            or payload.get("cmd")
            or payload.get("type")
            or ""
        ).strip().lower()
        req_id = payload.get("request_id")

        def _ack(ok: bool, message: str, **extra: Any) -> dict:
            out: dict[str, Any] = {
                "type": "ack",
                "command": cmd,
                "ok": bool(ok),
                "message": message,
                **extra,
            }
            if req_id is not None:
                out["request_id"] = req_id
            return out

        _ensure_listeners()

        if cmd == "ping":
            out: dict[str, Any] = {"type": "pong", "ok": True}
            if req_id is not None:
                out["request_id"] = req_id
            return out

        if cmd in ("thumbnails", "subscribe"):
            if "thumbnails" in payload or "enabled" in payload:
                val = payload.get("thumbnails", payload.get("enabled"))
                state_flags["thumbnails"] = bool(val)
            return _ack(True, f"thumbnails={'on' if state_flags['thumbnails'] else 'off'}",
                        thumbnails=state_flags["thumbnails"])

        if cmd == "pause":
            ok, msg = control.pause()
            return _ack(ok, msg)

        if cmd == "resume":
            ok, msg = control.resume()
            return _ack(ok, msg)

        if cmd == "cancel":
            ok, msg = control.stop()
            return _ack(ok, msg)

        if cmd == "stop":
            if hasattr(control, "stop_everything"):
                ok, msg = control.stop_everything(via="api")
            else:
                ok, msg = control.stop()
            return _ack(ok, msg)

        def _invoke_undo() -> tuple[bool, str]:
            undo_fn = getattr(control, "undo_last", None)
            if callable(undo_fn):
                try:
                    res = undo_fn()
                    if isinstance(res, tuple) and len(res) >= 2:
                        return bool(res[0]), str(res[1])
                    return bool(res), "Undone." if res else "Nothing to undo."
                except Exception as exc:
                    from nikki.core.app_log import report_error as _nikki_report_error
                    _nikki_report_error("api.app:459", exc)
                    return False, f"Undo failed ({type(exc).__name__})."
            try:
                from nikki.agent import files

                return files.undo_last()
            except Exception as exc:
                from nikki.core.app_log import report_error as _nikki_report_error
                _nikki_report_error("api.app:465", exc)
                return False, f"Undo unavailable ({type(exc).__name__})."

        if cmd == "steer":
            text = str(
                payload.get("text")
                or payload.get("message")
                or payload.get("instruction")
                or ""
            ).strip()
            if not text:
                return _ack(False, "text is required")
            mode = str(payload.get("mode") or "append").strip().lower()
            if mode not in ("append", "redirect"):
                return _ack(False, "mode must be 'append' or 'redirect'")
            if hasattr(control, "steer"):
                fn = control.steer
                if _accepts_kwarg(fn, "mode") and ("mode" in payload or mode != "append"):
                    ok, msg = fn(text, mode=mode)
                else:
                    ok, msg = fn(text)
            else:
                runner = runner_getter()
                steer_fn = getattr(runner, "steer", None)
                if callable(steer_fn):
                    if _accepts_kwarg(steer_fn, "mode") and ("mode" in payload or mode != "append"):
                        ok = bool(steer_fn(text, mode=mode))
                    else:
                        ok = bool(steer_fn(text))
                else:
                    ok = False
                msg = "Okay, doing that next." if ok else "Cannot steer current task."
            return _ack(ok, msg, mode=mode)

        if cmd == "undo":
            ok, msg = _invoke_undo()
            return _ack(ok, msg)

        if cmd == "overlay_clear":
            overlay_id = str(payload.get("id") or "").strip()
            runner = runner_getter()
            overlay_adapter = (
                (getattr(runner, "adapters", None) or {}).get("overlay")
                if runner is not None
                else None
            )
            adapter_pub = None
            if overlay_adapter is not None and callable(getattr(overlay_adapter, "clear", None)):
                adapter_pub = getattr(overlay_adapter, "_bus_publisher", None)
                try:
                    sig = inspect.signature(overlay_adapter.clear)
                    if len(sig.parameters) >= 1:
                        overlay_adapter.clear(overlay_id)
                    else:
                        overlay_adapter.clear()
                except Exception as _nikki_exc:
                    from nikki.core.app_log import report_error as _nikki_report_error
                    _nikki_report_error("api.app:520", _nikki_exc)
            ev_payload: dict[str, Any] = {"type": "coaching_overlay_clear"}
            if overlay_id:
                ev_payload["id"] = overlay_id
            bus = _ensure_bus_listener()
            forwarded_via_bus = False
            if adapter_pub is not None and bus is not None and (
                adapter_pub is bus or adapter_pub == getattr(bus, "publish", None)
            ):
                forwarded_via_bus = bool(getattr(app.state, "_bus_forwards_overlay", False))
            elif bus is not None and callable(getattr(bus, "publish", None)):
                try:
                    if overlay_id:
                        bus.publish("coaching_overlay_clear", id=overlay_id)
                    else:
                        bus.publish("coaching_overlay_clear")
                    forwarded_via_bus = bool(getattr(app.state, "_bus_forwards_overlay", False))
                except Exception:
                    forwarded_via_bus = False
            if not forwarded_via_bus:
                _publish(ev_payload)
            msg = f"Cleared overlay '{overlay_id}'." if overlay_id else "Cleared overlays."
            extra = {"id": overlay_id} if overlay_id else {}
            return _ack(True, msg, **extra)

        if cmd == "set_cursor_speed":
            norm = _normalize_cursor_speed(payload.get("speed"))
            if norm is None:
                return _ack(
                    False,
                    "Invalid cursor speed. Use 'slow', 'normal', 'fast', or a number from 0.1 to 5.0.",
                )
            try:
                from nikki.core import settings

                saved = bool(settings.save("NIKKI_AGENT_CURSOR_SPEED", norm))
            except Exception as exc:
                from nikki.core.app_log import report_error as _nikki_report_error
                _nikki_report_error("api.app:557", exc)
                return _ack(False, f"Could not save cursor speed ({type(exc).__name__}).")
            if not saved:
                return _ack(False, "Could not save cursor speed.")
            return _ack(True, f"Cursor speed set to {norm}.", speed=norm)

        if cmd in ("approve", "deny"):
            approved = cmd == "approve"
            approval_id = str(payload.get("approval_id") or payload.get("id") or "").strip()
            if not approval_id:
                return _ack(False, "approval_id is required")
            result = _decide_approval(approval_id, approved)
            ok = result == "decided"
            if ok:
                msg = "Approved." if approved else "Denied."
            elif result == "unavailable":
                msg = "Approvals are unavailable right now"
            elif result == "local_required":
                msg = "This action requires approval through Nikki's local voice or dialog."
            else:
                msg = "Approval not pending or expired"
            return _ack(ok, msg, approval_id=approval_id, approved=approved, decided_via="api", code=result)

        out_err: dict[str, Any] = {"type": "error", "ok": False, "command": cmd, "message": f"Unknown command: {cmd}"}
        if req_id is not None:
            out_err["request_id"] = req_id
        return out_err

    # --- Tasks ---

    @app.post("/v1/tasks", dependencies=[auth_dep])
    def start_task(body: TaskCreateRequest) -> dict:
        goal = (body.goal or "").strip()
        if not goal:
            raise HTTPException(status_code=400, detail="goal is required")
        runner = _ensure_runner_listener()
        if runner is not None and getattr(runner, "active", False):
            active_id = str(getattr(runner, "task_id", "") or "")
            active_status = str(getattr(runner, "status", "") or "active")
            detail = (
                f"A task is already running (id={active_id}, status={active_status}). "
                f"Cancel it via POST /v1/tasks/{active_id}/cancel or wait for it to finish."
                if active_id
                else "A task is already running"
            )
            raise HTTPException(status_code=409, detail=detail)
        if hasattr(control, "start_for_api"):
            ok, msg, task_id = control.start_for_api(goal, body.kind)
            _ensure_listeners()
        else:
            ok, msg = control.start(None, goal, body.kind)
            r = _ensure_runner_listener()
            _ensure_broker_listener()
            task_id = getattr(r, "task_id", "") if r is not None else ""
        if not ok:
            raise HTTPException(status_code=400, detail=msg)
        return {"task_id": task_id, "status": "created", "message": msg}

    @app.get("/v1/tasks", dependencies=[auth_dep])
    def list_tasks(limit: int = Query(30, ge=1, le=200)) -> dict:
        return {"tasks": store_getter().list_tasks(limit)}

    @app.get("/v1/tasks/{task_id}", dependencies=[auth_dep])
    def get_task(task_id: str) -> dict:
        runner = _ensure_runner_listener()
        if runner is not None and getattr(runner, "task_id", None) == task_id:
            return runner.view()
        row = store_getter().get_task(task_id)
        if row is None:
            raise HTTPException(status_code=404, detail="Task not found")
        row["steps"] = store_getter().events(task_id)
        return row

    @app.post("/v1/tasks/{task_id}/pause", dependencies=[auth_dep])
    def pause_task(task_id: str) -> dict:
        runner = _ensure_runner_listener()
        if runner is None or getattr(runner, "task_id", None) != task_id:
            raise HTTPException(status_code=404, detail="Active task not found")
        ok, msg = control.pause()
        return {"ok": ok, "message": msg}

    @app.post("/v1/tasks/{task_id}/resume", dependencies=[auth_dep])
    def resume_task(task_id: str) -> dict:
        runner = _ensure_runner_listener()
        if runner is None or getattr(runner, "task_id", None) != task_id:
            raise HTTPException(status_code=404, detail="Active task not found")
        ok, msg = control.resume()
        return {"ok": ok, "message": msg}

    @app.post("/v1/tasks/{task_id}/cancel", dependencies=[auth_dep])
    def cancel_task(task_id: str) -> dict:
        runner = _ensure_runner_listener()
        if runner is None or getattr(runner, "task_id", None) != task_id:
            raise HTTPException(status_code=404, detail="Active task not found")
        ok, msg = control.stop()
        return {"ok": ok, "message": msg}

    @app.post("/v1/tasks/{task_id}/undo", dependencies=[auth_dep])
    def undo_task(task_id: str) -> dict:
        runner = _ensure_runner_listener()
        has_runner = runner is not None and getattr(runner, "task_id", None) == task_id
        row = None if has_runner else store_getter().get_task(task_id)
        if not has_runner and row is None:
            raise HTTPException(status_code=404, detail="Task not found")
        undo_fn = getattr(control, "undo_last", None)
        if callable(undo_fn):
            try:
                res = undo_fn()
                if isinstance(res, tuple) and len(res) >= 2:
                    ok, msg = bool(res[0]), str(res[1])
                else:
                    ok, msg = bool(res), "Undone." if res else "Nothing to undo."
            except Exception as exc:
                ok, msg = False, f"Undo failed ({type(exc).__name__})."
        else:
            try:
                from nikki.agent import files

                ok, msg = files.undo_last()
            except Exception as exc:
                ok, msg = False, f"Undo unavailable ({type(exc).__name__})."
        return {"ok": ok, "message": msg, "task_id": task_id}

    # --- Approvals ---

    @app.post("/v1/stop", dependencies=[auth_dep])
    def stop_everything() -> dict:
        ok, msg = control.stop_everything(via="api")
        return {"ok": ok, "message": msg}

    @app.get("/v1/approvals", dependencies=[auth_dep])
    def list_approvals(state: str = Query("pending")) -> dict:
        store = store_getter()
        if state == "pending":
            rows = store.pending_approvals() if hasattr(store, "pending_approvals") else []
            return {"approvals": rows}
        raise HTTPException(status_code=400, detail="Only state=pending is supported")

    @app.post("/v1/approvals/{approval_id}", dependencies=[auth_dep])
    def decide_approval(approval_id: str, body: ApprovalDecisionRequest) -> dict:
        result = _decide_approval(approval_id, bool(body.approve))
        if result == "local_required":
            raise HTTPException(status_code=403, detail="Local voice or dialog approval required")
        if result == "unavailable":
            raise HTTPException(status_code=503, detail="Approvals are unavailable right now")
        if result == "stale":
            raise HTTPException(status_code=409, detail="Approval not pending or expired")
        if result != "decided":
            raise HTTPException(status_code=404, detail="Approval not found")
        return {"ok": True, "approval_id": approval_id, "approved": bool(body.approve), "decided_via": "api"}

    # --- SSE Events ---

    @app.get("/v1/events", dependencies=[auth_dep])
    async def stream_events(limit: int = Query(0, ge=0)) -> StreamingResponse:
        q: queue.Queue = queue.Queue(maxsize=256)
        with sub_lock:
            subscribers.append(q)

        _ensure_listeners()

        async def gen():
            sent = 0
            idle_ticks = 0
            try:
                yield f"data: {json.dumps({'type': 'connected'})}\n\n"
                sent += 1
                while limit == 0 or sent < limit:
                    _ensure_listeners()
                    try:
                        ev = q.get_nowait()
                        idle_ticks = 0
                        yield f"data: {json.dumps(ev, default=str)}\n\n"
                        sent += 1
                    except queue.Empty:
                        await asyncio.sleep(0.05)
                        if limit > 0:
                            idle_ticks += 1
                            if idle_ticks >= 15:
                                break
            finally:
                with sub_lock:
                    if q in subscribers:
                        subscribers.remove(q)

        return StreamingResponse(gen(), media_type="text/event-stream")

    # --- WebSocket Control Plane ---

    @app.websocket("/v1/ws")
    async def websocket_stream(
        websocket: WebSocket,
        thumbnails: bool = Query(True),
    ) -> None:
        tok = _extract_ws_token(websocket)
        creds = HTTPAuthorizationCredentials(scheme="Bearer", credentials=tok) if tok else None
        try:
            verifier(creds)
        except HTTPException:
            await websocket.close(code=4401)
            return

        await websocket.accept()
        q: queue.Queue = queue.Queue(maxsize=256)
        with sub_lock:
            subscribers.append(q)
        _ensure_listeners()

        send_lock = asyncio.Lock()
        stop_event = asyncio.Event()
        state_flags: dict[str, Any] = {"thumbnails": bool(thumbnails)}

        async def _ws_send(data: dict) -> None:
            async with send_lock:
                await websocket.send_text(json.dumps(data, default=str))

        initial: dict[str, Any] = {"type": "connected"}
        runner = runner_getter()
        if runner is not None and getattr(runner, "task_id", None):
            try:
                initial["task"] = runner.view()
            except Exception as _nikki_exc:
                from nikki.core.app_log import report_error as _nikki_report_error
                _nikki_report_error("api.app:778", _nikki_exc)
        await _ws_send(initial)

        async def _sender() -> None:
            last_thumb_at = 0.0
            last_thumb_b64: Optional[str] = None
            try:
                while not stop_event.is_set():
                    _ensure_listeners()
                    sent_any = False
                    while not stop_event.is_set():
                        try:
                            ev = q.get_nowait()
                        except queue.Empty:
                            break
                        if not state_flags["thumbnails"]:
                            if ev.get("type") in ("thumbnail", "frame", "screenshot"):
                                continue
                            if any(k in ev for k in ("thumbnail_b64", "screenshot_b64", "image_b64")):
                                ev = {
                                    k: v
                                    for k, v in ev.items()
                                    if k not in ("thumbnail_b64", "screenshot_b64", "image_b64")
                                }
                        await _ws_send(ev)
                        sent_any = True

                    if (
                        state_flags["thumbnails"]
                        and thumbnail_getter is not None
                        and (time.monotonic() - last_thumb_at) >= 0.5
                    ):
                        last_thumb_at = time.monotonic()
                        try:
                            frame = await asyncio.to_thread(thumbnail_getter)
                        except Exception:
                            frame = None
                        if frame and frame != last_thumb_b64:
                            last_thumb_b64 = frame
                            r = runner_getter()
                            await _ws_send({
                                "type": "thumbnail",
                                "task_id": getattr(r, "task_id", None) if r is not None else None,
                                "image_b64": frame,
                            })
                            sent_any = True

                    if not sent_any:
                        await asyncio.sleep(0.05)
            except (WebSocketDisconnect, RuntimeError):
                stop_event.set()

        async def _receiver() -> None:
            try:
                while not stop_event.is_set():
                    raw = await websocket.receive_text()
                    resp = await asyncio.to_thread(_handle_ws_command, raw, state_flags)
                    if resp is not None:
                        await _ws_send(resp)
            except (WebSocketDisconnect, RuntimeError):
                stop_event.set()

        try:
            async with anyio.create_task_group() as tg:
                async def _run_sender() -> None:
                    try:
                        await _sender()
                    finally:
                        stop_event.set()
                        tg.cancel_scope.cancel()

                async def _run_receiver() -> None:
                    try:
                        await _receiver()
                    finally:
                        stop_event.set()
                        tg.cancel_scope.cancel()

                tg.start_soon(_run_sender)
                tg.start_soon(_run_receiver)
        finally:
            with sub_lock:
                if q in subscribers:
                    subscribers.remove(q)

    # --- Chat ---

    @app.post("/v1/chat", dependencies=[auth_dep])
    def chat_turn(body: ChatRequest) -> dict:
        text = (body.text or "").strip()
        if not text:
            raise HTTPException(status_code=400, detail="text is required")
        handler = chat_handler or getattr(app.state, "chat_handler", None)
        if handler is None:
            raise HTTPException(status_code=503, detail="Nikki isn't ready to chat yet")
        try:
            turn = handler(text)
        except TimeoutError:
            raise HTTPException(status_code=504, detail="Nikki didn't answer in time")
        except ConnectionError:
            raise HTTPException(status_code=503, detail="Nikki isn't ready to chat yet")
        if isinstance(turn, dict):
            return {"reply": str(turn.get("reply") or ""), "muted": bool(turn.get("muted"))}
        return {"reply": turn or "", "muted": False}

    # --- Memory ---

    @app.get("/v1/memory/search", dependencies=[auth_dep])
    def search_memory(q: str = Query("")) -> dict:
        _require_personal_info()
        mem = _get_memory()
        query = (q or "").strip()
        if callable(getattr(mem, "search", None)):
            items = list(mem.search(query) or [])
            return {"items": items}
        if callable(getattr(mem, "all_facts", None)):
            facts = list(mem.all_facts() or [])
        elif callable(getattr(mem, "facts", None)):
            facts = list(mem.facts() or [])
        elif callable(getattr(mem, "list", None)):
            facts = list(mem.list() or [])
        else:
            facts = []
        if query:
            q_low = query.lower()
            facts = [f for f in facts if q_low in json.dumps(f, default=str).lower()]
        return {"items": facts}

    @app.delete("/v1/memory/{item_id}", dependencies=[auth_dep])
    def delete_memory(item_id: str) -> dict:
        _require_personal_info()
        from nikki.agent.approvals import Outcome
        from nikki.agent.schemas import AgentAction

        broker = _ensure_broker_listener()
        if broker is None:
            raise HTTPException(status_code=503, detail="Local approval service unavailable")
        action = AgentAction("memory", "delete_memory", {"item_id": item_id})
        task_id = broker.store.create_task("Approve memory deletion", "memory")
        req = broker.request(task_id, action, "local://memory", None,
                             f"Delete memories matching {item_id!r}?", tier="high")
        if broker.wait(req.approval_id) != Outcome.APPROVED:
            broker.store.update_task(task_id, status="cancelled")
            raise HTTPException(status_code=409, detail="Memory deletion was not approved")
        try:
            _require_personal_info()
        except HTTPException:
            broker.cancel(req.approval_id, Outcome.REVOKED)
            broker.store.update_task(task_id, status="cancelled")
            raise
        if broker.consume(req.approval_id, action, "local://memory", None) != Outcome.APPROVED:
            broker.store.update_task(task_id, status="cancelled")
            raise HTTPException(status_code=409, detail="Memory deletion approval is no longer valid")
        try:
            result = _delete_memory(item_id)
        except Exception:
            broker.complete(req.approval_id, False)
            broker.store.update_task(task_id, status="failed")
            raise
        broker.complete(req.approval_id, True)
        broker.store.update_task(task_id, status="completed")
        return result

    def _delete_memory(item_id: str) -> dict:
        mem = _get_memory()
        removed = 0
        if callable(getattr(mem, "delete", None)):
            res = mem.delete(item_id)
            removed = int(res) if isinstance(res, (int, bool)) else 0
        elif callable(getattr(mem, "forget_matching", None)):
            removed = int(mem.forget_matching(item_id) or 0)
            if removed == 0 and ":" in item_id and callable(getattr(mem, "forget", None)):
                pred, _, val = item_id.partition(":")
                removed = int(mem.forget(pred, val or None) or 0)
        elif callable(getattr(mem, "forget", None)):
            pred, _, val = item_id.partition(":")
            removed = int(mem.forget(pred, val or None) or 0)
        return {"ok": True, "removed": removed}

    # --- Audit ---

    @app.get("/v1/audit", dependencies=[auth_dep])
    def get_audit(since: float = Query(0.0), limit: int = Query(50, ge=1, le=500)) -> dict:
        rows = audit_getter().recent(limit)
        if since > 0:
            rows = [r for r in rows if float(r.get("ts") or 0.0) >= since]
        return {"entries": rows}

    @app.get("/v1/audit/verify", dependencies=[auth_dep])
    def verify_audit() -> dict:
        log_inst = audit_getter()
        ok, bad = log_inst.verify()
        return {"ok": ok, "bad_id": bad, "count": log_inst.count()}

    # --- Health ---

    @app.get("/v1/health", dependencies=[auth_dep])
    def health() -> dict:
        if health_getter is not None:
            raw = health_getter()
            payload = dict(raw) if isinstance(raw, Mapping) else {"ok": True}
        else:
            from nikki.ai import ollama_client

            payload = {"ok": True, "runtime": ollama_client.runtime_summary()}
        if "lifecycle" not in payload:
            payload["lifecycle"] = _lifecycle_health(lifecycle_getter)
        return payload

    return app


class LocalAPIServer:
    """Runs the FastAPI app on 127.0.0.1 in a background daemon thread."""

    def __init__(self, app: FastAPI, host: str = DEFAULT_LOCAL_API_HOST, port: int = DEFAULT_LOCAL_API_PORT) -> None:
        self.app = app
        self.host = host if host in ("127.0.0.1", "::1", "localhost") else DEFAULT_LOCAL_API_HOST
        self.port = int(port)
        self._server: Any = None
        self._thread: Optional[threading.Thread] = None
        self._socket: Any = None
        self._lock = threading.Lock()
        self.last_error: Optional[str] = None

    @property
    def running(self) -> bool:
        return bool(
            self._thread is not None
            and self._thread.is_alive()
            and self._server is not None
            and not getattr(self._server, "should_exit", False)
        )

    def start(self, wait_timeout: float = 3.0) -> bool:
        with self._lock:
            if self.running:
                return True
            self.last_error = None
            bind_host = "127.0.0.1" if self.host == "localhost" else self.host
            family = socket.AF_INET6 if ":" in bind_host else socket.AF_INET
            sock = socket.socket(family, socket.SOCK_STREAM)
            try:
                if os.name == "nt" and hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
                    sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
                sock.bind((bind_host, self.port))
                sock.listen(128)
                self.port = int(sock.getsockname()[1])
            except OSError as exc:
                self.last_error = str(exc)
                log.warning("LocalAPIServer could not bind %s:%s (%s)", bind_host, self.port, exc)
                try:
                    sock.close()
                except OSError:
                    pass
                return False

            import uvicorn

            config = uvicorn.Config(self.app, host=bind_host, port=self.port, log_level="warning")
            server = uvicorn.Server(config)
            self._server = server
            self._socket = sock

            def _serve() -> None:
                try:
                    server.run(sockets=[sock])
                except BaseException as exc:
                    self.last_error = str(exc)
                    log.warning("LocalAPIServer stopped unexpectedly (%s)", exc)

            thread = threading.Thread(target=_serve, name="nikki-local-api", daemon=True)
            self._thread = thread
            thread.start()

        deadline = time.monotonic() + max(0.2, float(wait_timeout))
        while time.monotonic() < deadline:
            if getattr(server, "started", False):
                return True
            if not thread.is_alive():
                self.stop()
                return False
            time.sleep(0.02)
        return thread.is_alive()

    def stop(self) -> None:
        with self._lock:
            server = self._server
            thread = self._thread
            sock = self._socket
            self._server = None
            self._thread = None
            self._socket = None
        if server is not None:
            server.should_exit = True
        if thread is not None and thread.is_alive():
            thread.join(timeout=3.0)
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass


_active_server_lock = threading.Lock()
_active_server: Optional[LocalAPIServer] = None


def get_local_api_server() -> Optional[LocalAPIServer]:
    with _active_server_lock:
        if _active_server is not None and _active_server.running:
            return _active_server
        return None


def start_local_api(
    *,
    host: str = DEFAULT_LOCAL_API_HOST,
    port: Optional[int] = None,
    app: Optional[FastAPI] = None,
    **app_kwargs: Any,
) -> Optional[LocalAPIServer]:
    global _active_server
    if not local_api_enabled():
        return None
    with _active_server_lock:
        if _active_server is not None and _active_server.running:
            return _active_server
        resolved_port = local_api_port() if port is None else int(port)
        try:
            target_app = app if app is not None else create_app(**app_kwargs)
            srv = LocalAPIServer(target_app, host=host, port=resolved_port)
            if not srv.start():
                return None
            _active_server = srv
            return srv
        except Exception as exc:
            log.warning("LocalAPIServer startup failed (%s)", exc)
            return None


def stop_local_api(server: Optional[LocalAPIServer] = None) -> None:
    global _active_server
    with _active_server_lock:
        target = server or _active_server
        if target is _active_server:
            _active_server = None
    if target is not None:
        try:
            target.stop()
        except Exception as exc:
            log.warning("LocalAPIServer stop failed (%s)", exc)

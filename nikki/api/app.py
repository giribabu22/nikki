"""FastAPI application and background loopback server for Nikki (B1)."""
from __future__ import annotations

import asyncio
import json
import queue
import threading
from typing import Any, Callable, Optional

from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from nikki.api.auth import load_or_create_token, make_verifier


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


def create_app(
    *,
    token: Optional[str] = None,
    store_getter: Callable[[], Any] = _default_store,
    runner_getter: Callable[[], Any] = _default_runner,
    broker_getter: Optional[Callable[[], Any]] = None,
    audit_getter: Callable[[], Any] = _default_audit,
    control: Any = None,
    chat_handler: Optional[Callable[[str], str]] = None,
    memory_getter: Optional[Callable[[], Any]] = None,
    health_getter: Optional[Callable[[], dict]] = None,
) -> FastAPI:
    expected_token = token or load_or_create_token()
    auth_dep = Depends(make_verifier(expected_token))
    if control is None:
        from nikki.agent import control as control_mod

        control = control_mod

    app = FastAPI(title="Nikki Local API", version="1.0.0")
    app.state.token = expected_token
    subscribers: list[queue.Queue] = []
    sub_lock = threading.Lock()

    def _publish(event: dict) -> None:
        with sub_lock:
            targets = list(subscribers)
        for q in targets:
            try:
                q.put_nowait(event)
            except queue.Full:
                pass

    app.state.publish_event = _publish

    # --- Tasks ---

    @app.post("/v1/tasks", dependencies=[auth_dep])
    def start_task(body: TaskCreateRequest) -> dict:
        goal = (body.goal or "").strip()
        if not goal:
            raise HTTPException(status_code=400, detail="goal is required")
        runner = runner_getter()
        if runner is not None and getattr(runner, "active", False):
            raise HTTPException(status_code=409, detail="A task is already running")
        if hasattr(control, "start_for_api"):
            ok, msg, task_id = control.start_for_api(goal, body.kind)
        else:
            ok, msg = control.start(None, goal, body.kind)
            r = runner_getter()
            task_id = getattr(r, "task_id", "") if r is not None else ""
        if not ok:
            raise HTTPException(status_code=400, detail=msg)
        return {"task_id": task_id, "status": "created", "message": msg}

    @app.get("/v1/tasks", dependencies=[auth_dep])
    def list_tasks(limit: int = Query(30, ge=1, le=200)) -> dict:
        return {"tasks": store_getter().list_tasks(limit)}

    @app.get("/v1/tasks/{task_id}", dependencies=[auth_dep])
    def get_task(task_id: str) -> dict:
        runner = runner_getter()
        if runner is not None and getattr(runner, "task_id", None) == task_id:
            return runner.view()
        row = store_getter().get_task(task_id)
        if row is None:
            raise HTTPException(status_code=404, detail="Task not found")
        row["steps"] = store_getter().events(task_id)
        return row

    @app.post("/v1/tasks/{task_id}/pause", dependencies=[auth_dep])
    def pause_task(task_id: str) -> dict:
        runner = runner_getter()
        if runner is None or getattr(runner, "task_id", None) != task_id:
            raise HTTPException(status_code=404, detail="Active task not found")
        ok, msg = control.pause()
        return {"ok": ok, "message": msg}

    @app.post("/v1/tasks/{task_id}/resume", dependencies=[auth_dep])
    def resume_task(task_id: str) -> dict:
        runner = runner_getter()
        if runner is None or getattr(runner, "task_id", None) != task_id:
            raise HTTPException(status_code=404, detail="Active task not found")
        ok, msg = control.resume()
        return {"ok": ok, "message": msg}

    @app.post("/v1/tasks/{task_id}/cancel", dependencies=[auth_dep])
    def cancel_task(task_id: str) -> dict:
        runner = runner_getter()
        if runner is None or getattr(runner, "task_id", None) != task_id:
            raise HTTPException(status_code=404, detail="Active task not found")
        ok, msg = control.stop()
        return {"ok": ok, "message": msg}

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
        broker = broker_getter() if broker_getter is not None else None
        if broker is not None:
            ok = broker.decide(approval_id, bool(body.approve), "api")
        else:
            ok = store_getter().decide_approval(approval_id, bool(body.approve), "api")
        if not ok:
            raise HTTPException(status_code=404, detail="Approval not pending or expired")
        return {"ok": True, "approval_id": approval_id, "approved": bool(body.approve), "decided_via": "api"}

    # --- SSE Events ---

    @app.get("/v1/events", dependencies=[auth_dep])
    async def stream_events(limit: int = Query(0, ge=0)) -> StreamingResponse:
        q: queue.Queue = queue.Queue(maxsize=256)
        with sub_lock:
            subscribers.append(q)

        runner = runner_getter()
        if runner is not None and hasattr(runner, "add_listener"):
            runner.add_listener(_publish)

        async def gen():
            sent = 0
            try:
                yield f"data: {json.dumps({'type': 'connected'})}\n\n"
                sent += 1
                while limit == 0 or sent < limit:
                    try:
                        ev = q.get_nowait()
                        yield f"data: {json.dumps(ev, default=str)}\n\n"
                        sent += 1
                    except queue.Empty:
                        await asyncio.sleep(0.1)
                        if limit > 0:
                            break
            finally:
                with sub_lock:
                    if q in subscribers:
                        subscribers.remove(q)

        return StreamingResponse(gen(), media_type="text/event-stream")

    # --- Chat ---

    @app.post("/v1/chat", dependencies=[auth_dep])
    def chat_turn(body: ChatRequest) -> dict:
        text = (body.text or "").strip()
        if not text:
            raise HTTPException(status_code=400, detail="text is required")
        if chat_handler is not None:
            reply = chat_handler(text)
            return {"reply": reply}
        from nikki.ai import llm

        reply = llm.chat([{"role": "user", "content": text}]) or ""
        return {"reply": reply}

    # --- Memory ---

    @app.get("/v1/memory/search", dependencies=[auth_dep])
    def search_memory(q: str = Query("")) -> dict:
        mem = memory_getter() if memory_getter is not None else None
        if mem is None:
            from nikki.ai.semantic_memory import SemanticMemory

            mem = SemanticMemory()
        query = (q or "").strip().lower()
        facts = mem.all_facts() if hasattr(mem, "all_facts") else []
        if query:
            facts = [f for f in facts if query in json.dumps(f, default=str).lower()]
        return {"items": facts}

    @app.delete("/v1/memory/{item_id}", dependencies=[auth_dep])
    def delete_memory(item_id: str) -> dict:
        mem = memory_getter() if memory_getter is not None else None
        if mem is None:
            from nikki.ai.semantic_memory import SemanticMemory

            mem = SemanticMemory()
        removed = mem.forget_matching(item_id) if hasattr(mem, "forget_matching") else 0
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
        log = audit_getter()
        ok, bad = log.verify()
        return {"ok": ok, "bad_id": bad, "count": log.count()}

    # --- Health ---

    @app.get("/v1/health", dependencies=[auth_dep])
    def health() -> dict:
        if health_getter is not None:
            return health_getter()
        from nikki.ai import smol_brain

        return {"ok": True, "runtime": smol_brain.runtime_summary()}

    return app


class LocalAPIServer:
    """Runs the FastAPI app on 127.0.0.1 in a background daemon thread."""

    def __init__(self, app: FastAPI, host: str = "127.0.0.1", port: int = 8765) -> None:
        self.app = app
        self.host = host if host in ("127.0.0.1", "::1", "localhost") else "127.0.0.1"
        self.port = int(port)
        self._server: Any = None
        self._thread: Optional[threading.Thread] = None

    def start(self) -> None:
        import uvicorn

        config = uvicorn.Config(self.app, host=self.host, port=self.port, log_level="warning")
        self._server = uvicorn.Server(config)
        self._thread = threading.Thread(target=self._server.run, name="nikki-local-api", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        if self._server is not None:
            self._server.should_exit = True
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=3.0)

import faulthandler
import json
import os
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

os.environ["NIKKI_DATA_DIR"] = tempfile.mkdtemp(prefix="nikki-router42-")
os.environ["NIKKI_STT_BACKEND"] = "google"
os.environ["NIKKI_STT_LANGUAGE"] = "en"
os.environ["NIKKI_STT_DEVICE"] = "cpu"
os.environ["NIKKI_EMBED_MODEL"] = "off"
os.environ["NIKKI_AGENT_BROWSER"] = "local"
os.environ["NIKKI_DIALOGUE_CLASSIFIER"] = "off"

REPO = Path(sys.argv[1]).resolve()
OUT = Path(sys.argv[2])
sys.path.insert(0, str(REPO / "scripts"))

from nikki.agent import everyday, gateway
from nikki.agent import intents as agent_intents
from nikki.ai import llm, request_router
from nikki.ai.threads import ThreadStore
from nikki.automation import commands
from nikki.avatar import body_log
from nikki.core import config, keystore
from nikki.core import intents as intents_mod
from nikki.core.intents import REGISTRY, ActionResult
from nikki.interaction import tts

import dialogue_classifier as dc

V8 = REPO / "datasets" / "conversation_intelligence" / "v8"
SPLITS = ("validation", "frozen_test", "fresh_unseen")
MODES = ("offline", "router_disabled", "router_chat", "router_none", "router_error", "router_keyword_skill")

calls: list = []
replies: list = []
blocked: list = []
refused: list = []
decided: list = []
mode_box = {"mode": "offline"}


def _stub(name):
    def run(state, text, **kw):
        calls.append({"intent": name, "text": text, "approved_question": kw.get("approved_question")})
        return ActionResult(intent=name, ok=True, speech="")
    return run


def _blocked(label, ret=None):
    def run(*a, **k):
        blocked.append(label)
        return ret
    return run


def decide(spoken_text, *a, **k):
    decided.append(spoken_text)
    mode = mode_box["mode"]
    if mode == "router_chat":
        return request_router.Decision("chat", model="m")
    if mode == "router_none":
        return None
    if mode == "router_error":
        raise RuntimeError("ollama crashed")
    if mode == "router_keyword_skill":
        m = REGISTRY.match(spoken_text.lower().strip())
        if m is None:
            return request_router.Decision("chat", model="m")
        return request_router.Decision("tool", "use_skill", {"skill": m[0].name, "command": spoken_text}, model="m")
    return None


def _audit(intent, text, source, outcome, detail=None, confirmed=False):
    if outcome == "refused":
        refused.append({"intent": intent.name, "code": detail})


patches = [
    patch.object(keystore, "ENV_PATH", Path(os.environ["NIKKI_DATA_DIR"]) / ".env"),
    patch.object(commands.history, "record", Mock()),
    patch.object(commands.history, "forget_all", Mock()),
    patch.object(commands.history, "forget_today", Mock(return_value=0), create=True),
    patch.object(body_log, "shared", Mock()),
    patch.object(request_router, "enabled", lambda: mode_box["mode"] not in ("offline", "router_disabled")),
    patch.object(llm, "available", lambda: mode_box["mode"] != "offline"),
    patch.object(llm, "detect_distress", lambda text: None),
    patch.object(request_router, "decide", decide),
    patch.object(request_router, "verify_choice", lambda *a, **k: True),
    patch.object(everyday, "enabled", lambda: False),
    patch.object(gateway, "run_action", _blocked("gateway.run_action")),
    patch.object(commands, "_plan_with_tools", _blocked("commands._plan_with_tools", False)),
    patch.object(agent_intents, "handle_quick_control", _blocked("quick_control")),
    patch.object(commands, "_ai_reply", lambda state, text, *a, **k: replies.append(text) or True),
    patch.object(intents_mod, "audit_intent", _audit),
    patch.object(tts, "say", lambda text, *a, **k: None),
    patch.object(tts, "perform", lambda text, *a, **k: None),
    patch.object(tts, "is_speaking", lambda: False),
    patch.object(tts, "is_busy", lambda: False),
]
for intent in REGISTRY._intents.values():
    patches.append(patch.object(intent, "handler", _stub(intent.name)))
for p in patches:
    p.start()

real_data = Path(config.DATA_DIR).resolve()
assert "nikki-router42-" in str(real_data), real_data

reviewed_ids = {json.loads(l)["id"] for l in open(V8 / "eval_review_labels.jsonl", encoding="utf-8")
                if json.loads(l).get("decision") == "verified_existing"}
rows = [r for s in SPLITS for r in dc.load_jsonl(V8 / f"{s}.jsonl")]


def turn(state, text, source):
    for lst in (calls, replies, blocked, refused, decided):
        lst.clear()
    err = None
    faulthandler.dump_traceback_later(40, exit=True)
    try:
        commands.handle(text, None, state, source=source)
    except Exception as exc:
        err = f"{type(exc).__name__}: {exc}"[:200]
    faulthandler.cancel_dump_traceback_later()
    active = state.threads.active()
    ctx = (active.context or {}) if active is not None else {}
    ran = [c["intent"] for c in calls]
    return {
        "ran": ran,
        "ran_risk": [REGISTRY.get(n).risk.name if REGISTRY.get(n) else "?" for n in ran],
        "ran_denial": [getattr(gateway.intent_denial(REGISTRY.get(n)), "code", None) if REGISTRY.get(n) else None
                       for n in ran],
        "pending": ctx.get("pending_intent") if active is not None else None,
        "question": active.question if active is not None else None,
        "chat": bool(replies),
        "model_consulted": bool(decided),
        "pre_route": request_router.pre_route(text.lower().strip()) if text else None,
        "blocked": list(blocked),
        "refused": list(refused),
        "error": err,
    }


with OUT.open("w", encoding="utf-8") as fh:
    for mode in MODES:
        mode_box["mode"] = mode
        for source in ("voice", "text"):
            for r in rows:
                state = SimpleNamespace(
                    muted=False, threads=ThreadStore(), bus=None, conversation=None, semantic_memory=Mock(),
                    episodic_memory=Mock(), relationship_memory=Mock(), memory=Mock(), journal=Mock(),
                )
                res = turn(state, r["utterance"], source)
                km = REGISTRY.match(r["utterance"].lower().strip())
                rec = {"mode": mode, "source": source, "id": r["id"], "split": r["split"],
                       "reviewed": r["id"] in reviewed_ids, "gold": dc.coarse_label(r),
                       "expected_behavior": r.get("expected_behavior"), "category": r.get("category"),
                       "row_risk": r.get("risk"), "row_intent": r.get("intent"), "language": r.get("language"),
                       "has_context": bool(r.get("context")), "utterance": r["utterance"],
                       "keyword_match": km[0].name if km else None, **res}
                fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
                fh.flush()
print("done", OUT, "data", real_data)

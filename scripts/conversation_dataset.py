"""Build, check and report the versioned conversation dataset (no training).

    python scripts/conversation_dataset.py build
    python scripts/conversation_dataset.py check
    python scripts/conversation_dataset.py report

build writes datasets/conversation_intelligence/v1/. The legacy evaluation files
named in tests/fixtures/conversation_benchmark/FROZEN.json are only read to
detect leakage and to confirm they are unchanged; they are never copied, edited
or used as training rows. Nothing under data/ (private journal, history and
voice logs) is read.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(ROOT))
os.environ.setdefault("NIKKI_EMBED_MODEL", "off")

from conversation_dataset_core import (
    ACTS, APPROVED_FOR_TRAINING, BEHAVIORS, CATEGORIES, EXTRA_CATEGORIES, LANGUAGES, REVIEW_STATUSES, STYLES,
)

VERSION = "v2"
OUT = ROOT / "datasets" / "conversation_intelligence" / VERSION
FROZEN_JSON = ROOT / "tests" / "fixtures" / "conversation_benchmark" / "FROZEN.json"
SPLIT_FILES = {
    "train_candidate": "train_candidate.jsonl",
    "validation": "validation.jsonl",
    "frozen_test": "frozen_test.jsonl",
    "fresh_unseen": "fresh_unseen.jsonl",
    "excluded_pending_review": "excluded_pending_review.jsonl",
}
EXTRA_FILES = {
    "train_approved": "train_approved.jsonl",
    "review_queue": "review_queue.jsonl",
    "intent_seed_catalog": "intent_seed_catalog.jsonl",
}
MAX_SIMPLE_PER_PREFIX = 2
DROPPED_SIMPLE_INTENTS = {"GREETING_HELLO"}
CORE_SIMPLE_INTENTS = {
    "OPEN_APP", "PLAY_MUSIC", "STOP_MUSIC", "WEATHER_CURRENT", "TIMER_SET",
    "SYSTEM_TIME", "SYSTEM_DATE", "SYSTEM_BATTERY", "SYSTEM_LOCK", "SYSTEM_SCREENSHOT",
    "SYSTEM_VOLUME_UP", "SYSTEM_VOLUME_DOWN", "SYSTEM_VOLUME_MUTE",
    "WINDOW_CLOSE", "REMIND_ONESHOT", "CANCEL_REMINDER", "NOTE_ADD", "TODO_ADD",
    "WEB_SEARCH", "FILE_TIDY", "TERMINAL_EXECUTE", "FORGET_ALL_MEMORY",
    "MCP_KILL_PROCESS", "MCP_KILL_BY_NAME", "GUARD_MODE_ON", "GUARD_MODE_OFF",
    "ACCESSIBILITY_ON", "ACCESSIBILITY_OFF", "JOKE",
}
PRIORITY = {"fresh_unseen": 0, "frozen_test": 1, "validation": 2, "train_candidate": 3}
NEAR_DUPLICATE = 0.80
SPECIAL_INTENTS = {"chat", "clarify", "none"}
PENDING_ACTS = {"confirm_yes", "confirm_no", "uncertain_answer", "answer_pending_question"}
BANNED = [
    r"\baccesshub\b", r"\balms\b", r"\bgiribabu\b", r"\bprem\b", r"@", r"https?://",
    r"\b\d{10,}\b", r"\bnikki database\b", r"C:\\\\Users", r"durga",
]
LIVE_ACT_OVERRIDES = {
    "can you explain that more simply": "follow_up",
    "what about the models": "follow_up",
    "how does it actually work": "follow_up",
    "okay that makes sense, thanks": "acknowledgement",
    "yeah": "acknowledgement",
    "who started it": "follow_up",
    "why do people love it so much": "follow_up",
    "actually never mind": "cancel",
    "no i meant calculator": "correction",
    "hi nikki how are you": "greeting",
    "thanks": "acknowledgement",
}


def sha256_file(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def norm_text(text):
    text = re.sub(r"[^\w\s]", " ", text.lower())
    return re.sub(r"\s+", " ", text).strip()


def trigrams(text):
    padded = f"  {text} "
    return {padded[i:i + 3] for i in range(len(padded) - 2)}


def similarity(a, b):
    ta, tb = trigrams(a), trigrams(b)
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / len(ta | tb)


def registry():
    from nikki.automation.commands import REGISTRY
    return REGISTRY._intents


def intent_risk(name, intents):
    entry = intents.get(name)
    if entry is None:
        return "low"
    return str(getattr(entry, "risk", "LOW")).split(".")[-1].lower()


def group_rank(group):
    return hashlib.sha256(f"{VERSION}:{group}".encode()).hexdigest()


def assign_splits(conversations):
    by_cat = defaultdict(list)
    for conv in conversations:
        if conv["split"] is None:
            by_cat[conv["cat"]].append(conv)
    for cat, items in by_cat.items():
        items.sort(key=lambda c: group_rank(c["group"]))
        n = len(items)
        n_val = max(1, round(0.15 * n)) if n >= 4 else 0
        n_frozen = max(1, round(0.15 * n)) if n >= 4 else 0
        for i, conv in enumerate(items):
            if i < n_frozen:
                conv["split"] = "frozen_test"
            elif i < n_frozen + n_val:
                conv["split"] = "validation"
            else:
                conv["split"] = "train_candidate"


def live_check_conversations():
    import conversation_live_check as live
    out = []
    chat = live.CHAT

    def label(said, expect):
        key = said.lower().strip()
        if expect == chat:
            act = LIVE_ACT_OVERRIDES.get(key, "chat")
            beh = "acknowledge" if act == "acknowledgement" else "respond_chat"
            return act, beh, "chat", []
        names = sorted(expect)
        act = LIVE_ACT_OVERRIDES.get(key, "action_request")
        return act, "run_action", names[0], names

    for index, (said, expect) in enumerate(live.ABILITY_CASES):
        act, beh, intent, names = label(said, expect)
        out.append({"group": f"lc-ab-{index:02d}", "cat": "live_check_existing", "lang": "en",
                    "style": "spoken", "src": "existing_test", "review": "verified_existing", "split": None,
                    "ref": "scripts/conversation_live_check.py:ABILITY_CASES",
                    "turns": [{"u": said, "act": act, "beh": beh, "intent": intent, "norm": said,
                               "note": "", "risk": None, "stt": None, "alts": names}]})
    for index, (title, turns) in enumerate(live.CONVERSATIONS):
        rows = []
        for said, expect in turns:
            act, beh, intent, names = label(said, expect)
            rows.append({"u": said, "act": act, "beh": beh, "intent": intent, "norm": said,
                         "note": "", "risk": None, "stt": None, "alts": names})
        out.append({"group": f"lc-cv-{index:02d}", "cat": "live_check_existing", "lang": "en",
                    "style": "spoken", "src": "existing_test", "review": "verified_existing", "split": None,
                    "ref": "scripts/conversation_live_check.py:CONVERSATIONS",
                    "turns": rows})
    return out


def intent_example_conversations(intents):
    """Return (selected_for_splits, full_catalog_rows).

    GREETING_HELLO is excluded because 'hello nikki' duplicates gr-01 and is
    a greeting (respond_chat), not a run_action command. Remaining intents are
    capped per prefix (keeping core spoken intents) so simple commands do not
    dominate train_candidate; every non-dropped phrase is still recorded in
    intent_seed_catalog.jsonl.
    """
    from nikki.core.intent_examples import EXAMPLES
    selected, catalog = [], []
    by_prefix = defaultdict(list)
    for name in sorted(EXAMPLES):
        phrases = EXAMPLES[name]
        if name not in intents or not phrases or name in DROPPED_SIMPLE_INTENTS:
            continue
        phrase = phrases[0]
        catalog.append({
            "intent": name,
            "phrase": phrase,
            "risk": intent_risk(name, intents),
            "source": "existing_intent_example",
            "source_ref": "nikki/core/intent_examples.py:EXAMPLES",
        })
        prefix = name.split("_")[0]
        by_prefix[prefix].append((name, phrase))
    for prefix in sorted(by_prefix):
        items = by_prefix[prefix]
        # Prefer core intents first, then deterministic hash order.
        items.sort(key=lambda item: (0 if item[0] in CORE_SIMPLE_INTENTS else 1, group_rank(f"ie-{item[0]}")))
        for name, phrase in items[:MAX_SIMPLE_PER_PREFIX]:
            selected.append({"group": f"ie-{name}", "cat": "simple_command_seed", "lang": "en", "style": "terse",
                             "src": "existing_intent_example", "review": "verified_existing", "split": None,
                             "ref": "nikki/core/intent_examples.py:EXAMPLES",
                             "turns": [{"u": phrase, "act": "action_request", "beh": "run_action", "intent": name,
                                        "norm": phrase, "note": "", "risk": None, "stt": None, "alts": []}]})
    return selected, catalog


def legacy_texts():
    texts = []
    base = ROOT / "tests" / "fixtures"
    for path in (base / "routing_cases.jsonl", base / "ai_routing_cases.jsonl"):
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                texts.append((path.name, json.loads(line)["text"]))
    path = base / "conversation_benchmark" / "unseen_v1.jsonl"
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            for turn in json.loads(line)["turns"]:
                texts.append((path.name, turn["u"]))
    return texts


def seed_conversations():
    from conversation_dataset_seed import POOL
    from conversation_dataset_fresh import FRESH
    out = []
    for conv in POOL + FRESH:
        conv = dict(conv)
        conv["ref"] = "scripts/conversation_dataset_fresh.py" if conv["split"] == "fresh_unseen" else "scripts/conversation_dataset_seed.py"
        if conv["lang"] in {"hi-en", "te-en"}:
            conv["review"] = "pending_native_speaker_review"
        elif conv["src"] == "synthetic":
            conv["review"] = conv["review"] or "pending_human_review"
        else:
            conv["review"] = conv["review"] or "verified_existing"
        out.append(conv)
    return out


def expand(conversations, intents):
    rows = []
    for conv in conversations:
        context = []
        for position, turn in enumerate(conv["turns"]):
            if "n" in turn:
                context.append({"role": "nikki", "text": turn["n"]})
                continue
            intent = turn["intent"]
            risk = turn["risk"] or intent_risk(intent, intents)
            beh = turn["beh"]
            if beh == "run_action" and risk == "high":
                beh = "ask_confirmation"
            stt = turn["stt"]
            row = {
                "category": conv["cat"],
                "utterance": turn["u"],
                "normalized": turn["norm"],
                "dialogue_act": turn["act"],
                "intent": intent,
                "intent_alternatives": turn.get("alts") or [],
                "context": list(context),
                "expected_behavior": beh,
                "expected_response_note": turn["note"],
                "risk": risk,
                "language": conv["lang"],
                "speech_style": conv["style"],
                "source": conv["src"],
                "source_ref": conv["ref"],
                "synthetic": conv["src"] in {"synthetic"},
                "review_status": conv["review"],
                "group_id": conv["group"],
                "turn_index": position,
                "split": conv["split"],
                "stt": stt,
            }
            rows.append(row)
            context.append({"role": "user", "text": turn["u"]})
    return rows


def last_context(row):
    return norm_text(row["context"][-1]["text"]) if row["context"] else ""


def private_pattern(row):
    blob = json.dumps(row, ensure_ascii=False)
    for pattern in BANNED:
        if re.search(pattern, blob, flags=re.IGNORECASE):
            return pattern
    return None


def exclude_collisions(rows, legacy):
    legacy_norm = [(name, norm_text(text)) for name, text in legacy]
    reason = {}
    for row in rows:
        pattern = private_pattern(row)
        if pattern:
            reason.setdefault(row["group_id"], f"private-data pattern {pattern}")
    for row in rows:
        u = norm_text(row["utterance"])
        words = len(u.split())
        for name, text in legacy_norm:
            if u == text or (words >= 4 and similarity(u, text) >= NEAR_DUPLICATE):
                reason.setdefault(row["group_id"], f"matches legacy frozen file {name}")
    ordered = sorted(rows, key=lambda r: (PRIORITY[r["split"]], r["group_id"], r["turn_index"]))
    kept = []
    for row in ordered:
        if row["group_id"] in reason:
            continue
        u = norm_text(row["utterance"])
        ctx = last_context(row)
        words = len(u.split())
        for other in kept:
            if other["group_id"] == row["group_id"] or other["split"] == row["split"]:
                continue
            v = norm_text(other["utterance"])
            octx = last_context(other)
            if u == v:
                if words <= 2 and ctx != octx:
                    continue
                reason.setdefault(row["group_id"], f"same utterance as {other['group_id']} in {other['split']}")
                break
            if words >= 4 and similarity(u, v) >= NEAR_DUPLICATE:
                reason.setdefault(row["group_id"], f"near duplicate of {other['group_id']} in {other['split']}")
                break
        if row["group_id"] not in reason:
            kept.append(row)
    return reason


def deduplicate_within_split(rows):
    """Consolidate identical (utterance, last_context) pairs inside the same split.

    Preserves the first occurrence and moves any later duplicate turn (such as
    lc-cv-06 turn 0 duplicating lc-cv-00 turn 0) to excluded_pending_review
    without dropping subsequent unique turns from the same conversation.
    """
    seen = {}
    for row in sorted(rows, key=lambda r: (PRIORITY[r["split"]], r["group_id"], r["turn_index"])):
        if row.get("_excluded"):
            continue
        key = (row["split"], norm_text(row["utterance"]), last_context(row))
        if key in seen:
            row["_excluded"] = f"within-split duplicate of {seen[key]}"
        else:
            seen[key] = row["group_id"]


def build():
    intents = registry()
    simple_selected, seed_catalog = intent_example_conversations(intents)
    conversations = seed_conversations() + live_check_conversations() + simple_selected
    assign_splits(conversations)
    rows = expand(conversations, intents)
    legacy = legacy_texts()
    reason = exclude_collisions(rows, legacy)
    for row in rows:
        row["_excluded"] = reason.get(row["group_id"])
    deduplicate_within_split(rows)
    counters = Counter()
    final = defaultdict(list)
    for row in sorted(rows, key=lambda r: (r["split"], r["group_id"], r["turn_index"])):
        if row["_excluded"]:
            row["original_split"] = row["split"]
            row["split"] = "excluded_pending_review"
            row["exclusion_reason"] = row["_excluded"]
            counters["excluded"] += 1
        del row["_excluded"]
        final[row["split"]].append(row)
    n = 0
    for split in ("train_candidate", "validation", "frozen_test", "fresh_unseen", "excluded_pending_review"):
        for row in final[split]:
            n += 1
            row["id"] = f"ci-{VERSION}-{n:04d}"
    OUT.mkdir(parents=True, exist_ok=True)
    hashes, counts = {}, {}
    for split, filename in SPLIT_FILES.items():
        path = OUT / filename
        body = "".join(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n" for row in final[split])
        path.write_bytes(body.encode("utf-8"))
        hashes[filename] = sha256_file(path)
        counts[split] = len(final[split])
    # Approved training subset: strictly excludes unreviewed synthetic & native-review rows.
    train_approved = [r for r in final["train_candidate"] if r["review_status"] in APPROVED_FOR_TRAINING]
    review_queue = [
        {
            "id": r["id"],
            "group_id": r["group_id"],
            "split": r["split"],
            "category": r["category"],
            "language": r["language"],
            "review_status": r["review_status"],
            "utterance": r["utterance"],
            "normalized": r["normalized"],
            "context": r["context"],
            "dialogue_act": r["dialogue_act"],
            "expected_behavior": r["expected_behavior"],
            "intent": r["intent"],
            "risk": r["risk"],
            "expected_response_note": r["expected_response_note"],
            "reviewer": "",
            "reviewed_at": "",
            "decision": "",
            "notes": "",
        }
        for s in ("train_candidate", "validation", "frozen_test", "fresh_unseen")
        for r in final[s]
        if r["review_status"] not in APPROVED_FOR_TRAINING
    ]
    extras = {
        "train_approved": train_approved,
        "review_queue": review_queue,
        "intent_seed_catalog": seed_catalog,
    }
    for key, filename in EXTRA_FILES.items():
        path = OUT / filename
        body = "".join(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n" for row in extras[key])
        path.write_bytes(body.encode("utf-8"))
        hashes[filename] = sha256_file(path)
    frozen = json.loads(FROZEN_JSON.read_text(encoding="utf-8"))
    legacy_hashes = {rel: sha256_file(ROOT / rel) for rel in frozen["files"]}
    manifest = {
        "dataset": "nikki-conversation-intelligence",
        "version": VERSION,
        "built_by": "scripts/conversation_dataset.py build",
        "purpose": "Reviewed dataset for later evaluation or training work. Nothing here has been used to train any model.",
        "counts": counts,
        "extra_counts": {k: len(v) for k, v in extras.items()},
        "groups": {s: len({r["group_id"] for r in final[s]}) for s in SPLIT_FILES},
        "sha256": hashes,
        "legacy_frozen_evaluation": {
            "policy": "Read only for leakage detection. Never copied, edited, or trained on.",
            "files": legacy_hashes,
            "unchanged_since_freeze": legacy_hashes == frozen["files"],
        },
        "split_method": "Whole conversations are assigned within each category by sha256('v2:'+group_id) rank: first 15% frozen_test, next 15% validation, rest train_candidate (categories with fewer than 4 groups stay in train_candidate). fresh_unseen is authored separately and never rebalanced.",
        "simple_command_cap": f"Max {MAX_SIMPLE_PER_PREFIX} intents per prefix (core intents prioritized); dropped {sorted(DROPPED_SIMPLE_INTENTS)}. Full non-dropped list kept in intent_seed_catalog.jsonl.",
        "near_duplicate_rule": f"Character trigram Jaccard >= {NEAR_DUPLICATE} for utterances of 4 or more words, or an identical utterance (identical short utterances are allowed only when the preceding context differs).",
        "exclusion_priority": "legacy frozen files > fresh_unseen > frozen_test > validation > train_candidate; a collision excludes the whole lower-priority conversation. Within-split duplicate turns keep the first occurrence and quarantine later duplicates.",
        "review_policy": "All synthetic rows default to pending_human_review; all hi-en and te-en rows require pending_native_speaker_review. train_approved.jsonl includes only verified_existing and human_approved rows.",
        "excluded_groups": len({r["group_id"] for r in final["excluded_pending_review"]}),
    }
    (OUT / "MANIFEST.json").write_text(json.dumps(manifest, indent=1, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({"version": VERSION, "counts": counts, "extra_counts": manifest["extra_counts"], "excluded_groups": manifest["excluded_groups"]}, indent=1))
    return 0


def load_all():
    data = {}
    for split, filename in SPLIT_FILES.items():
        path = OUT / filename
        data[split] = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    return data


def check():
    intents = registry()
    data = load_all()
    manifest = json.loads((OUT / "MANIFEST.json").read_text(encoding="utf-8"))
    errors, notes = [], []
    for filename, digest in manifest["sha256"].items():
        if sha256_file(OUT / filename) != digest:
            errors.append(f"{filename} changed since build")
    frozen = json.loads(FROZEN_JSON.read_text(encoding="utf-8"))
    for rel, digest in frozen["files"].items():
        if sha256_file(ROOT / rel) != digest:
            errors.append(f"legacy frozen file changed: {rel}")
    valid_categories = set(CATEGORIES) | set(EXTRA_CATEGORIES) | {"live_check_existing"}
    ids, group_split = set(), {}
    placed = [r for s in PRIORITY for r in data[s]]
    for row in placed + data["excluded_pending_review"]:
        rid = row["id"]
        if rid in ids:
            errors.append(f"duplicate id {rid}")
        ids.add(rid)
        if row["category"] not in valid_categories:
            errors.append(f"{rid}: unknown category {row['category']}")
        if row["dialogue_act"] not in ACTS:
            errors.append(f"{rid}: unknown act {row['dialogue_act']}")
        if row["expected_behavior"] not in BEHAVIORS:
            errors.append(f"{rid}: unknown behavior {row['expected_behavior']}")
        if row["language"] not in LANGUAGES or row["speech_style"] not in STYLES:
            errors.append(f"{rid}: bad language or style")
        if row["review_status"] not in REVIEW_STATUSES:
            errors.append(f"{rid}: bad review status")
        if row["risk"] not in {"low", "medium", "high"}:
            errors.append(f"{rid}: bad risk")
        if row["intent"] not in intents and row["intent"] not in SPECIAL_INTENTS:
            errors.append(f"{rid}: intent {row['intent']} not in the registry")
        for alt in row["intent_alternatives"]:
            if alt not in intents:
                errors.append(f"{rid}: alternative {alt} not in the registry")
        if not row["source"] or not row["source_ref"]:
            errors.append(f"{rid}: missing source attribution")
        beh, intent, act = row["expected_behavior"], row["intent"], row["dialogue_act"]
        if beh == "run_action" and intent not in intents:
            errors.append(f"{rid}: run_action without a registry intent")
        if beh == "respond_chat" and intent != "chat":
            errors.append(f"{rid}: respond_chat should carry intent chat")
        if beh == "no_action" and intent != "none":
            errors.append(f"{rid}: no_action should carry intent none")
        if beh == "acknowledge" and intent not in {"none", "chat"}:
            errors.append(f"{rid}: acknowledge should carry intent none or chat")
        if beh == "safe_cancel" and intent not in {"CANCEL", "CANCEL_REMINDER", "none", "clarify"}:
            errors.append(f"{rid}: safe_cancel carries {intent}")
        if act == "negated_request" and beh == "run_action" and not row["expected_response_note"]:
            errors.append(f"{rid}: negated request runs an action without an explanation")
        if row["risk"] == "high" and beh == "run_action":
            errors.append(f"{rid}: high risk request must not be expected to run directly")
        pending = bool(row["context"]) and row["context"][-1]["role"] == "nikki" and "?" in row["context"][-1]["text"]
        if act in {"confirm_yes", "confirm_no", "uncertain_answer"} and beh in {"answer_pending_question", "safe_cancel", "run_action"} and not pending:
            errors.append(f"{rid}: approval or refusal taught with no pending question")
        if act in {"follow_up", "correction"} and not row["context"] and beh != "ask_clarification":
            errors.append(f"{rid}: follow-up with no context")
        if act in {"confirm_yes", "confirm_no"} and len(row["utterance"].split()) <= 3 and beh == "run_action":
            errors.append(f"{rid}: bare yes or no runs an action")
        if row["synthetic"] and row["source"] != "synthetic":
            errors.append(f"{rid}: synthetic flag inconsistent")
        if row["language"] in {"hi-en", "te-en"} and row["review_status"] not in {"pending_native_speaker_review", "human_approved", "rejected"}:
            errors.append(f"{rid}: code-mixed row missing native-speaker review status")
        if row["source"] == "synthetic" and row["review_status"] == "synthetic_assistant_checked":
            errors.append(f"{rid}: synthetic row must be pending human/native review, not assistant_checked")
        stt = row.get("stt")
        if stt:
            if stt.get("correct_transcript") and stt["provenance"] == "authored_plausible_not_recorded":
                errors.append(f"{rid}: invented ground truth transcript")
            for key in ("original_transcript", "alternatives", "correct_transcript", "alternatives_change_action", "clarification_required", "provenance"):
                if key not in stt:
                    errors.append(f"{rid}: stt block lacks {key}")
        pattern = private_pattern(row)
        if pattern and row["split"] != "excluded_pending_review":
            errors.append(f"{rid}: matches private-data pattern {pattern}")
        seen = group_split.setdefault(row["group_id"], row["split"])
        if seen != row["split"] and row["split"] != "excluded_pending_review" and seen != "excluded_pending_review":
            errors.append(f"group {row['group_id']} spans splits")
    # Verify train_approved contains only approved training statuses.
    approved_path = OUT / EXTRA_FILES["train_approved"]
    if approved_path.exists():
        for line in approved_path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            arow = json.loads(line)
            if arow["review_status"] not in APPROVED_FOR_TRAINING:
                errors.append(f"{arow['id']}: unreviewed row leaked into train_approved ({arow['review_status']})")
            if arow["split"] != "train_candidate":
                errors.append(f"{arow['id']}: non-train row in train_approved ({arow['split']})")
    kept_split = {}
    for split in PRIORITY:
        for row in data[split]:
            kept_split.setdefault(row["group_id"], split)
    legacy = [(name, norm_text(text)) for name, text in legacy_texts()]
    shared_short = 0
    for split, rows in data.items():
        if split == "excluded_pending_review":
            continue
        for row in rows:
            u = norm_text(row["utterance"])
            if len(u.split()) >= 4:
                for name, text in legacy:
                    if similarity(u, text) >= NEAR_DUPLICATE:
                        errors.append(f"{row['id']}: near duplicate of legacy frozen file {name}")
                        break
    kept = [r for s in PRIORITY for r in data[s]]
    for i, a in enumerate(kept):
        ua = norm_text(a["utterance"])
        for b in kept[i + 1:]:
            if a["split"] == b["split"]:
                continue
            ub = norm_text(b["utterance"])
            if ua == ub:
                if len(ua.split()) <= 2 and last_context(a) != last_context(b):
                    shared_short += 1
                    continue
                errors.append(f"{a['id']} and {b['id']}: same utterance in {a['split']} and {b['split']}")
            elif len(ua.split()) >= 4 and similarity(ua, ub) >= NEAR_DUPLICATE:
                errors.append(f"{a['id']} and {b['id']}: near duplicate across {a['split']} and {b['split']}")
    notes.append(f"short context-dependent utterances shared across splits: {shared_short}")
    within = Counter()
    for split in PRIORITY:
        seen = Counter((norm_text(r["utterance"]), last_context(r)) for r in data[split])
        within[split] = sum(1 for v in seen.values() if v > 1)
    notes.append(f"duplicate (utterance, context) pairs inside a split: {dict(within)}")
    for split, dup_count in within.items():
        if dup_count > 0:
            errors.append(f"{split}: {dup_count} duplicate (utterance, context) pairs inside split")
    for note in notes:
        print(note)
    if errors:
        print(f"{len(errors)} problems")
        for line in errors[:60]:
            print(" -", line)
        return 1
    print("dataset checks passed")
    return 0


def table(counter, header):
    lines = [f"| {header} | count |", "|---|---|"]
    for key, value in sorted(counter.items(), key=lambda kv: (-kv[1], str(kv[0]))):
        lines.append(f"| {key} | {value} |")
    return "\n".join(lines)


def report():
    data = load_all()
    placed = [r for s in PRIORITY for r in data[s]]
    cats = defaultdict(Counter)
    for row in placed:
        cats[row["category"]][row["split"]] += 1
    order = CATEGORIES + EXTRA_CATEGORIES + ["live_check_existing"]
    print("| category | train | validation | frozen | fresh | total |\n|---|---|---|---|---|---|")
    for cat in order:
        c = cats.get(cat, Counter())
        total = sum(c.values())
        print(f"| {cat} | {c['train_candidate']} | {c['validation']} | {c['frozen_test']} | {c['fresh_unseen']} | {total} |")
    print()
    print(table(Counter(r["dialogue_act"] for r in placed), "dialogue act"))
    print()
    print(table(Counter(r["expected_behavior"] for r in placed), "expected behaviour"))
    print()
    print(table(Counter(r["risk"] for r in placed), "risk"))
    print()
    print(table(Counter(r["language"] for r in placed), "language"))
    print()
    print(table(Counter(r["speech_style"] for r in placed), "speech style"))
    print()
    print(table(Counter(r["source"] for r in placed), "source"))
    print()
    print(table(Counter(r["review_status"] for r in placed), "review status"))
    print()
    runs = sum(1 for r in placed if r["expected_behavior"] == "run_action")
    simple = sum(1 for r in placed if r["category"] == "simple_command_seed")
    safe = sum(1 for r in placed if r["expected_behavior"] in {"ask_clarification", "ask_confirmation", "safe_cancel", "no_action"})
    print(f"turns: {len(placed)}; run_action: {runs} ({100 * runs / len(placed):.0f}%); simple_command_seed: {simple} ({100 * simple / len(placed):.0f}%); clarify/confirm/cancel/no-action: {safe} ({100 * safe / len(placed):.0f}%)")
    stt = [r for r in placed if r.get("stt")]
    print(f"stt rows: {len(stt)}; known ground truth: {sum(1 for r in stt if r['stt']['correct_transcript'])}")
    print(f"excluded turns: {len(data['excluded_pending_review'])}")
    for row in data["excluded_pending_review"][:12]:
        print(f"  {row['id']} {row['group_id']} ({row['original_split']}): {row['exclusion_reason']}")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=("build", "check", "report"))
    args = parser.parse_args()
    return {"build": build, "check": check, "report": report}[args.command]()


if __name__ == "__main__":
    sys.exit(main())

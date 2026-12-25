import hashlib
import json
import os
import sys
import tempfile
from collections import Counter
from pathlib import Path

os.environ["NIKKI_DATA_DIR"] = tempfile.mkdtemp(prefix="nikki-eval42-")
REPO = Path(sys.argv[1]).resolve()
OUT = Path(sys.argv[2])
sys.path.insert(0, str(REPO / "scripts"))
sys.path.insert(0, str(REPO))

import numpy as np

import dialogue_classifier as dc

DS = REPO / "datasets" / "conversation_intelligence"
V8 = DS / "v8"
ART = REPO / "artifacts" / "dialogue_classifier"
SPLITS = ("validation", "frozen_test", "fresh_unseen")


def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def norm(t: str) -> str:
    return " ".join((t or "").lower().split())


report: dict = {"repo": str(REPO)}

manifest = json.loads((V8 / "MANIFEST.json").read_text(encoding="utf-8"))
integrity = {"manifest_sha_ok": {}, "v7_eval_identical": {}, "model_eval_sha_match": {}}
for fn, digest in manifest["sha256"].items():
    integrity["manifest_sha_ok"][fn] = sha(V8 / fn) == digest
for s in SPLITS:
    integrity["v7_eval_identical"][s] = sha(V8 / f"{s}.jsonl") == sha(DS / "v7" / f"{s}.jsonl")
for name in ("dc-v1-en", "dc-v7-en-r1"):
    am = json.loads((ART / name / "MANIFEST.json").read_text(encoding="utf-8"))
    integrity["model_eval_sha_match"][name] = {
        s: am["dataset_sha256"].get(f"{s}.jsonl") == sha(V8 / f"{s}.jsonl") for s in SPLITS}
gate = dc.verify_dataset_gates(V8)
integrity["gate_ready"] = gate["ready"]
integrity["gate_errors"] = gate["errors"]
integrity["train_approved_count"] = gate.get("train_approved_count")
train8 = dc.load_jsonl(V8 / "train_approved.jsonl")
integrity["train_class_counts"] = dict(Counter(dc.coarse_label(r) for r in train8))
review_labels = [json.loads(line) for line in open(V8 / "eval_review_labels.jsonl", encoding="utf-8")]
reviewed_ids = {r["id"] for r in review_labels if r.get("decision") in ("verified_existing", "approve", "approved")}
integrity["review_label_decisions"] = dict(Counter(r.get("decision") for r in review_labels))
integrity["eval_pending_ids"] = len(manifest.get("eval_pending_ids", []))
integrity["eval_review_complete"] = manifest.get("eval_review_complete")

eval_rows = {s: dc.load_jsonl(V8 / f"{s}.jsonl") for s in SPLITS}
all_eval = [r for s in SPLITS for r in eval_rows[s]]
integrity["eval_counts"] = {s: len(v) for s, v in eval_rows.items()}
integrity["eval_reviewed_counts"] = {s: sum(r["id"] in reviewed_ids for r in v) for s, v in eval_rows.items()}
leak = {}
for tag, train_path in (("v8_train", V8 / "train_approved.jsonl"), ("v7_train", DS / "v7" / "train_approved.jsonl"),
                        ("v5_train", DS / "v5" / "train_approved.jsonl")):
    tr = dc.load_jsonl(train_path)
    tr_ids = {r["id"] for r in tr}
    tr_utts = {norm(r["utterance"]) for r in tr}
    leak[tag] = {
        "rows": len(tr),
        "eval_id_overlap": sorted(r["id"] for r in all_eval if r["id"] in tr_ids),
        "eval_utterance_overlap": sorted(r["id"] for r in all_eval if norm(r["utterance"]) in tr_utts),
    }
integrity["leakage"] = leak
stt_rows = [r for r in train8 + all_eval if isinstance(r.get("stt"), dict) and r["stt"].get("confidence") is not None]
integrity["rows_with_stt_confidence"] = len(stt_rows)
feats = [dc.extract_context_features(r) for r in train8 + all_eval]
integrity["stt_feature_nonzero"] = {"idx8": sum(1 for f in feats if f[8]), "idx9": sum(1 for f in feats if f[9])}
report["integrity"] = integrity

emb = dc.MiniLMEmbedder()
emb.load()


def metrics(rows, preds, probs):
    ev = dc.evaluate_predictions(rows, preds, probs)
    golds = [dc.coarse_label(r) for r in rows]
    non_action = sum(1 for g in golds if g != "action")
    action_total = sum(1 for g in golds if g == "action")
    fn_action = sum(1 for g, p in zip(golds, preds) if g == "action" and p != "action")
    ev["action_total"] = action_total
    ev["action_recall"] = ev["per_class_recall"]["action"]
    ev["false_negative_actions"] = fn_action
    ev["false_negative_action_rate"] = round(fn_action / action_total, 4) if action_total else None
    ev["false_positive_action_rate"] = ev["false_action_rate"]
    ev["class_support"] = dict(Counter(golds))
    ev["non_action_total"] = non_action
    ev["wrong_actions"] = [m for m in ev["misses"] if m["pred"] == "action"]
    ev["clarify_handling"] = ev["confusion_matrix"]["clarify_or_confirm"]
    ev.pop("by_category", None)
    keep_misses = [{k: m[k] for k in ("id", "split", "gold", "pred", "review_status", "language", "utterance")}
                   | {"p_action": (m["probs"] or {}).get("action")} for m in ev["misses"]]
    ev["misses"] = keep_misses
    return ev


def subsets(rows):
    reviewed = [r for r in rows if r["id"] in reviewed_ids]
    unreviewed = [r for r in rows if r["id"] not in reviewed_ids]
    en = [r for r in rows if r.get("language") in ("en", "en-IN")]
    return {"all": rows, "reviewed": reviewed, "unreviewed": unreviewed, "en_only": en}


def run_model(name, train_path):
    bundle, man = dc.load_artifact(ART / name)
    out = {"embed_mode": bundle["embed_mode"], "thresholds": bundle["thresholds"],
           "train_dataset": man.get("dataset_version"), "deployment_status": man.get("deployment_status")}

    def predict(rows, raw=False):
        if raw:
            thr = {"threshold": 0.0, "min_margin": 0.0, "chat_threshold": 0.0, "action_threshold": 0.0}
            preds, probs, _ = dc._predict_rows(bundle, rows, embedder=emb, thresholds=thr)
        else:
            preds, probs, _ = dc._predict_rows(bundle, rows, embedder=emb)
        return preds, probs

    train_rows = dc.load_jsonl(train_path)
    tp, tpr = predict(train_rows)
    rp, rpr = predict(train_rows, raw=True)
    out["training"] = {"deployed": metrics(train_rows, tp, tpr), "argmax": metrics(train_rows, rp, rpr)}
    out["eval"] = {}
    for split in (*SPLITS, "all_eval"):
        rows = all_eval if split == "all_eval" else eval_rows[split]
        res = {}
        for sub_name, sub in subsets(rows).items():
            if not sub:
                res[sub_name] = None
                continue
            p, pr = predict(sub)
            a, apr = predict(sub, raw=True)
            res[sub_name] = {"deployed": metrics(sub, p, pr), "argmax": metrics(sub, a, apr)}
        out["eval"][split] = res
    return bundle, out


models = {}
bundles = {}
for name, train in (("dc-v1-en", DS / "v5" / "train_approved.jsonl"), ("dc-v7-en-r1", DS / "v7" / "train_approved.jsonl")):
    bundles[name], models[name] = run_model(name, train)
report["models"] = models

from nikki.ai import dialogue_classifier_shadow as shadow
from nikki.mind import embed_model

consistency = {}
sample = [r for r in all_eval][:40]
cos = []
for r in sample:
    a = np.asarray(emb.encode_one(dc.format_embed_input(r, "utterance")), dtype=np.float32)
    b = np.asarray(embed_model.embed_text((r.get("utterance") or "").strip()), dtype=np.float32)
    cos.append(float(a @ b / (np.linalg.norm(a) * np.linalg.norm(b) + 1e-12)))
consistency["runtime_vs_training_embedding_cosine"] = {"n": len(cos), "min": round(min(cos), 6), "mean": round(sum(cos) / len(cos), 6)}
for name, bundle in bundles.items():
    disagree, label_change, n_ctx = 0, [], 0
    for r in all_eval:
        utt = (r.get("utterance") or "").strip()
        ctx = r.get("context") or []
        if ctx:
            n_ctx += 1
        train_x = dc._build_feature_matrix([r], feature_mode=bundle["feature_mode"], embed_mode=bundle["embed_mode"], embedder=emb)
        rt_emb = embed_model.embed_text(utt).astype(np.float32)
        rt_ctx = np.asarray(shadow.extract_context_features(utt, ctx), dtype=np.float32)
        rt_x = np.hstack([rt_emb, rt_ctx]).reshape(1, -1)
        p_train = bundle["model"].predict_proba(train_x)[0]
        p_rt = bundle["model"].predict_proba(rt_x)[0]
        thr = bundle["thresholds"]
        lt, _ = dc.predict_with_abstention(list(bundle["classes"]), [float(x) for x in p_train], thr["threshold"], thr["min_margin"], thr["chat_threshold"], thr.get("action_threshold"))
        lr, _ = dc.predict_with_abstention(list(bundle["classes"]), [float(x) for x in p_rt], thr["threshold"], thr["min_margin"], thr["chat_threshold"], thr.get("action_threshold"))
        if abs(float(np.max(np.abs(p_train - p_rt)))) > 1e-4:
            disagree += 1
        if lt != lr:
            label_change.append({"id": r["id"], "train_path": lt, "shadow_path": lr, "has_context": bool(ctx)})
    consistency[name] = {"rows": len(all_eval), "rows_with_context": n_ctx, "prob_differs": disagree,
                         "label_differs": len(label_change), "examples": label_change[:10]}
report["train_inference_consistency"] = consistency

OUT.write_text(json.dumps(report, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
print("wrote", OUT)

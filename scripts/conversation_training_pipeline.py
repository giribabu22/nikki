"""Automated, gated training pipeline orchestrator for Nikki Conversation Intelligence.

Never auto-approves synthetic data, never bypasses review provenance, never overwrites
active models, never installs packages silently, and never auto-deploys candidates.
All production switches require explicit human approval via `approve-model`.

Commands:
    python scripts/conversation_training_pipeline.py status [--dataset latest|v5]
    python scripts/conversation_training_pipeline.py validate-dataset [--dataset latest|v5]
    python scripts/conversation_training_pipeline.py check-gates [--dataset latest|v5]
    python scripts/conversation_training_pipeline.py train-classifier [--dataset latest|v5] [--version AUTO] [--force]
    python scripts/conversation_training_pipeline.py evaluate-classifier --artifact PATH [--dataset latest|v5]
    python scripts/conversation_training_pipeline.py run-qlora-experiment
    python scripts/conversation_training_pipeline.py train-router
    python scripts/conversation_training_pipeline.py evaluate-router
    python scripts/conversation_training_pipeline.py compare-models --candidate VER [--baseline VER]
    python scripts/conversation_training_pipeline.py report [--out PATH]
    python scripts/conversation_training_pipeline.py run-eligible [--dataset latest|v5] [--force]
    python scripts/conversation_training_pipeline.py register-artifact --artifact PATH
    python scripts/conversation_training_pipeline.py approve-model --version VER --approved-by NAME
    python scripts/conversation_training_pipeline.py rollback --model-name NAME --approved-by NAME
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import conversation_dataset_review as cdr  # noqa: E402
import dialogue_classifier as dc  # noqa: E402

DATASETS_ROOT = ROOT / "datasets" / "conversation_intelligence"
POLICY_PATH = DATASETS_ROOT / "pipeline_policy.json"
ARTIFACTS_ROOT = ROOT / "artifacts"
CLASSIFIER_ARTIFACTS = ARTIFACTS_ROOT / "dialogue_classifier"
REGISTRY_PATH = ARTIFACTS_ROOT / "model_registry" / "registry.json"
REPORTS_DIR = ARTIFACTS_ROOT / "reports"

_VERSION_RE = re.compile(r"^v(\d+)$")


def load_policy(path: Path = POLICY_PATH) -> dict[str, Any]:
    if not path.exists():
        raise FileNotFoundError(f"Missing pipeline policy file: {path}")
    return json.loads(path.read_text(encoding="utf-8"))


def detect_latest_dataset(datasets_root: Path = DATASETS_ROOT) -> str:
    versions: list[tuple[int, str]] = []
    if not datasets_root.exists():
        raise FileNotFoundError(f"Datasets root not found: {datasets_root}")
    for child in datasets_root.iterdir():
        if child.is_dir() and (child / "MANIFEST.json").exists():
            m = _VERSION_RE.match(child.name)
            if m:
                versions.append((int(m.group(1)), child.name))
    if not versions:
        raise FileNotFoundError(f"No versioned datasets with MANIFEST.json in {datasets_root}")
    versions.sort()
    return versions[-1][1]


def resolve_dataset_dir(dataset: str, datasets_root: Path = DATASETS_ROOT) -> tuple[str, Path]:
    ver = detect_latest_dataset(datasets_root) if dataset == "latest" else dataset
    ds_dir = datasets_root / ver
    if not ds_dir.is_dir():
        raise FileNotFoundError(f"Dataset directory not found: {ds_dir}")
    return ver, ds_dir


def _atomic_write_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = (json.dumps(data, indent=2, ensure_ascii=False, sort_keys=True) + "\n").encode("utf-8")
    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="wb",
            dir=str(path.parent),
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as tmp:
            tmp_path = Path(tmp.name)
            tmp.write(payload)
            tmp.flush()
            os.fsync(tmp.fileno())
        os.replace(str(tmp_path), str(path))
        tmp_path = None
    finally:
        if tmp_path is not None:
            try:
                tmp_path.unlink(missing_ok=True)
            except OSError:
                pass


def load_registry(registry_path: Path = REGISTRY_PATH) -> dict[str, Any]:
    if not registry_path.exists():
        return {"schema_version": "1.0", "models": [], "active_approved": {}}
    return json.loads(registry_path.read_text(encoding="utf-8"))


def save_registry(registry: dict[str, Any], registry_path: Path = REGISTRY_PATH) -> None:
    _atomic_write_json(registry_path, registry)


def compute_trigger_fingerprint(dataset_dir: Path, policy: dict[str, Any], model_name: str) -> str:
    """Hash training data + validation + policy parameters so duplicate runs are detected."""
    h = hashlib.sha256()
    h.update(model_name.encode("utf-8"))
    for fname in ("train_approved.jsonl", "validation.jsonl", "MANIFEST.json"):
        p = dataset_dir / fname
        if p.exists():
            h.update(fname.encode("utf-8"))
            h.update(p.read_bytes())
    h.update(json.dumps(policy.get("classifier", {}), sort_keys=True).encode("utf-8"))
    return h.hexdigest()


def check_retrain_eligibility(
    dataset_dir: Path,
    policy: dict[str, Any],
    registry: dict[str, Any],
    *,
    model_name: str = "nikki_dialogue_act_classifier",
    force: bool = False,
) -> dict[str, Any]:
    """Decide whether meaningful new approved data exists vs latest registered run."""
    fp = compute_trigger_fingerprint(dataset_dir, policy, model_name)
    approved_count = len(dc.load_jsonl(dataset_dir / "train_approved.jsonl"))
    min_delta = int(policy.get("classifier", {}).get("min_new_approved_for_retrain", 10))
    runs = [m for m in registry.get("models", []) if m.get("model_name") == model_name]

    if force:
        return {"eligible": True, "reason": "forced_by_user", "fingerprint": fp, "approved_count": approved_count, "new_examples": None}
    if not runs:
        return {"eligible": True, "reason": "initial_model_run", "fingerprint": fp, "approved_count": approved_count, "new_examples": approved_count}

    if any(r.get("trigger_fingerprint") == fp for r in runs):
        return {
            "eligible": False,
            "reason": "duplicate_run_blocked_identical_dataset_and_policy_fingerprint",
            "fingerprint": fp,
            "approved_count": approved_count,
            "new_examples": 0,
        }

    latest_count = max(int(r.get("train_approved_count", 0)) for r in runs)
    delta = approved_count - latest_count
    if delta < min_delta:
        return {
            "eligible": False,
            "reason": f"insufficient_new_approved_examples (delta={delta} < min_new_approved_for_retrain={min_delta})",
            "fingerprint": fp,
            "approved_count": approved_count,
            "new_examples": delta,
        }
    return {
        "eligible": True,
        "reason": f"new_approved_data_reached_threshold (delta={delta} >= {min_delta})",
        "fingerprint": fp,
        "approved_count": approved_count,
        "new_examples": delta,
    }


def validate_dataset_full(
    dataset_dir: Path,
    policy: dict[str, Any],
    *,
    frozen_json: Path = dc.FROZEN_JSON,
    require_frozen: bool = True,
) -> dict[str, Any]:
    """Run manifest, frozen, provenance, leakage, class-count, and review-QA checks."""
    cls_cfg = policy.get("classifier", {})
    aud_cfg = policy.get("review_audit", {})
    min_per_class = int(cls_cfg.get("min_approved_per_class", dc.MIN_APPROVED_PER_CLASS))
    gate = dc.verify_dataset_gates(
        dataset_dir,
        min_per_class=min_per_class,
        frozen_json=frozen_json,
        require_frozen=require_frozen,
    )
    errors = list(gate["errors"])
    warnings: list[str] = []
    audit_summary: dict[str, Any] = {}

    hist_path = dataset_dir / "review_history.jsonl"
    queue_path = dataset_dir / "review_queue.jsonl"
    if hist_path.exists() and queue_path.exists():
        queue = cdr.load_jsonl(queue_path)
        history, parse_errors = cdr.load_jsonl_strict(hist_path)
        if parse_errors:
            errors.extend(parse_errors)
        else:
            aud = cdr.audit_review_history(
                queue,
                history,
                rapid_seconds=float(aud_cfg.get("rapid_approval_seconds", 2.0)),
            )
            audit_summary = {
                "total_history_lines": aud["total_history_lines"],
                "unique_ids": aud["unique_ids"],
                "flagged_count": len(aud["flagged"]),
                "flagged_ids": [f["id"] for f in aud["flagged"]],
                "superseded_count": len(aud["superseded"]),
            }
            for f in aud["flagged"]:
                if "contradictory_note" in f["reasons"] and aud_cfg.get("block_on_contradictory_notes", True):
                    errors.append(f"Review audit block: {f['id']} has contradictory approve note={f['notes']!r}")
                else:
                    warnings.append(f"Review audit warning: {f['id']} flagged {f['reasons']}")

    return {
        "ready": len(errors) == 0,
        "dataset": str(dataset_dir),
        "train_approved_count": gate["train_approved_count"],
        "class_counts": gate["class_counts"],
        "min_per_class": min_per_class,
        "errors": errors,
        "warnings": warnings,
        "review_audit": audit_summary,
    }


def register_candidate(
    manifest: dict[str, Any],
    artifact_dir: Path,
    *,
    dataset_dir: Path,
    policy: dict[str, Any],
    registry_path: Path = REGISTRY_PATH,
    trigger_reason: str = "manual_register",
) -> dict[str, Any]:
    registry = load_registry(registry_path)
    model_name = manifest["model_name"]
    version = manifest["model_version"]
    existing_idx = next(
        (i for i, m in enumerate(registry["models"]) if m.get("model_name") == model_name and m.get("model_version") == version),
        None,
    )
    prev_active = (registry.get("active_approved") or {}).get(model_name)
    entry = {
        "model_name": model_name,
        "architecture": manifest.get("model_family"),
        "selected_candidate": manifest.get("selected_candidate"),
        "model_version": version,
        "dataset_version": manifest.get("dataset_version"),
        "dataset_sha256": manifest.get("dataset_sha256", {}),
        "train_approved_count": manifest.get("train_approved_count", 0),
        "train_class_counts": manifest.get("train_class_counts", {}),
        "training_config": {
            "feature_mode": manifest.get("feature_mode"),
            "feature_version": manifest.get("feature_version"),
            "embed_mode": manifest.get("embed_mode"),
            "thresholds": manifest.get("thresholds"),
            "scope": manifest.get("scope"),
        },
        "hyperparameters": manifest.get("hyperparameters", {}),
        "trained_at": manifest.get("trained_at"),
        "training_seconds": manifest.get("training_seconds"),
        "evaluation_results": {
            "validation": manifest.get("validation_summary", {}),
            "frozen_test": manifest.get("frozen_test_summary", {}),
            "fresh_unseen": manifest.get("fresh_unseen_summary", {}),
        },
        "resources": manifest.get("resources", {}),
        "previous_model_version": prev_active,
        "approval_status": "pending_owner_approval",
        "deployment_status": "shadow_candidate_only",
        "artifact_dir": str(artifact_dir),
        "artifact_sha256": manifest.get("artifact_sha256", {}),
        "trigger_fingerprint": compute_trigger_fingerprint(dataset_dir, policy, model_name),
        "trigger_reason": trigger_reason,
    }
    if existing_idx is not None:
        # Never silently wipe an already-approved record.
        prev = registry["models"][existing_idx]
        if prev.get("approval_status") == "approved":
            raise ValueError(f"Refusing to overwrite approved model version {model_name}:{version}")
        registry["models"][existing_idx] = entry
    else:
        registry["models"].append(entry)
    save_registry(registry, registry_path)
    return entry


def compare_model_entries(candidate: dict[str, Any], baseline: dict[str, Any] | None, policy: dict[str, Any]) -> dict[str, Any]:
    """Compare candidate against currently approved baseline and production gates."""
    cls_cfg = policy.get("classifier", {})
    max_fa = int(cls_cfg.get("max_false_actions", 0))
    min_f1 = float(cls_cfg.get("min_macro_f1_for_production", 0.85))
    max_p90 = float(cls_cfg.get("max_p90_latency_ms", 10.0))

    c_ev = candidate.get("evaluation_results", {})
    c_ft = c_ev.get("frozen_test", {})
    c_fr = c_ev.get("fresh_unseen", {})
    c_val = c_ev.get("validation", {})
    c_p90 = float(((candidate.get("resources") or {}).get("single_turn_latency_ms") or {}).get("p90_ms", 0.0))

    production_checks = {
        "zero_false_actions_val": c_val.get("false_actions", 999) <= max_fa,
        "zero_false_actions_frozen": c_ft.get("false_actions", 999) <= max_fa,
        "zero_false_actions_fresh": c_fr.get("false_actions", 999) <= max_fa,
        "macro_f1_ge_target_frozen": float(c_ft.get("macro_f1", 0.0)) >= min_f1,
        "macro_f1_ge_target_fresh": float(c_fr.get("macro_f1", 0.0)) >= min_f1,
        "latency_p90_ok": c_p90 <= max_p90,
    }

    delta = None
    regressed_false_actions = False
    if baseline is not None:
        b_ev = baseline.get("evaluation_results", {})
        b_ft = b_ev.get("frozen_test", {})
        b_fr = b_ev.get("fresh_unseen", {})
        b_val = b_ev.get("validation", {})
        delta = {
            "val_macro_f1": round(float(c_val.get("macro_f1", 0.0)) - float(b_val.get("macro_f1", 0.0)), 4),
            "frozen_macro_f1": round(float(c_ft.get("macro_f1", 0.0)) - float(b_ft.get("macro_f1", 0.0)), 4),
            "fresh_macro_f1": round(float(c_fr.get("macro_f1", 0.0)) - float(b_fr.get("macro_f1", 0.0)), 4),
            "frozen_false_actions": int(c_ft.get("false_actions", 0)) - int(b_ft.get("false_actions", 0)),
            "fresh_false_actions": int(c_fr.get("false_actions", 0)) - int(b_fr.get("false_actions", 0)),
        }
        regressed_false_actions = (delta["frozen_false_actions"] > 0 or delta["fresh_false_actions"] > 0)

    all_prod_ok = all(production_checks.values()) and not regressed_false_actions
    return {
        "candidate_version": candidate.get("model_version"),
        "baseline_version": baseline.get("model_version") if baseline else None,
        "production_checks": production_checks,
        "delta_vs_baseline": delta,
        "regressed_false_actions": regressed_false_actions,
        "recommendation": (
            "eligible_for_owner_approval"
            if all_prod_ok
            else "hold_shadow_candidate_only"
        ),
    }


def approve_model_version(
    model_version: str,
    approved_by: str,
    *,
    policy: dict[str, Any],
    registry_path: Path = REGISTRY_PATH,
    allow_shadow_approval: bool = False,
) -> dict[str, Any]:
    """Explicitly approve a registered model version (never auto-called)."""
    rev_err = dc.validate_reviewer_name(approved_by)
    if rev_err or cdr.is_placeholder_reviewer(approved_by):
        raise ValueError(f"Invalid approver identity {approved_by!r}: {rev_err or 'placeholder not allowed'}")
    registry = load_registry(registry_path)
    target = next((m for m in registry["models"] if m.get("model_version") == model_version), None)
    if target is None:
        raise KeyError(f"Model version not found in registry: {model_version}")
    cmp_res = compare_model_entries(target, None, policy)
    ev = target.get("evaluation_results", {})
    if any(ev.get(sp, {}).get("false_actions", 1) > 0 for sp in ("validation", "frozen_test", "fresh_unseen")):
        raise RuntimeError(f"Cannot approve {model_version}: non-zero false actions on evaluation split")
    if not allow_shadow_approval and cmp_res["recommendation"] != "eligible_for_owner_approval":
        raise RuntimeError(
            f"Cannot approve {model_version} for production: failed gates {cmp_res['production_checks']}. "
            "Pass --allow-shadow-only only to endorse shadow logging."
        )
    model_name = target["model_name"]
    prev = (registry.get("active_approved") or {}).get(model_name)
    target["previous_model_version"] = prev if prev != model_version else target.get("previous_model_version")
    target["approval_status"] = "approved_shadow" if allow_shadow_approval else "approved"
    target["deployment_status"] = "shadow_approved_manual_enable" if allow_shadow_approval else "approved_manual_enable"
    target["approved_by"] = approved_by.strip()
    target["approved_at"] = dc.utc_now_iso()
    registry.setdefault("active_approved", {})[model_name] = model_version
    save_registry(registry, registry_path)
    return target


def rollback_model(
    model_name: str,
    approved_by: str,
    *,
    registry_path: Path = REGISTRY_PATH,
) -> dict[str, Any]:
    """Roll registry active pointer back to previous_model_version (does not touch nikki/ config)."""
    rev_err = dc.validate_reviewer_name(approved_by)
    if rev_err or cdr.is_placeholder_reviewer(approved_by):
        raise ValueError(f"Invalid approver identity {approved_by!r}: {rev_err or 'placeholder not allowed'}")
    registry = load_registry(registry_path)
    current_ver = (registry.get("active_approved") or {}).get(model_name)
    if not current_ver:
        raise RuntimeError(f"No active approved version registered for {model_name}")
    current = next((m for m in registry["models"] if m.get("model_name") == model_name and m.get("model_version") == current_ver), None)
    prev_ver = current.get("previous_model_version") if current else None
    if not prev_ver:
        raise RuntimeError(f"No previous_model_version recorded for {model_name}:{current_ver}")
    prev = next((m for m in registry["models"] if m.get("model_name") == model_name and m.get("model_version") == prev_ver), None)
    if prev is None:
        raise RuntimeError(f"Previous version {prev_ver} missing from registry")
    registry["active_approved"][model_name] = prev_ver
    current["deployment_status"] = "rolled_back"
    current["rolled_back_at"] = dc.utc_now_iso()
    current["rolled_back_by"] = approved_by.strip()
    prev["deployment_status"] = "active_rollback_target"
    save_registry(registry, registry_path)
    return {"model_name": model_name, "rolled_back_from": current_ver, "active_now": prev_ver}


def check_qlora_readiness(policy: dict[str, Any]) -> dict[str, Any]:
    """Audit isolated QLoRA dependencies, VRAM, and disk space without installing anything."""
    qcfg = policy.get("qlora", {})
    req_pkgs = ("torch", "transformers", "peft", "trl", "bitsandbytes", "accelerate")
    installed = {p: (importlib.util.find_spec(p) is not None) for p in req_pkgs}
    # Guard against workspace `datasets/` namespace shadowing HF `datasets`.
    hf_datasets_ok = False
    try:
        import datasets as _ds  # type: ignore
        hf_datasets_ok = hasattr(_ds, "load_dataset")
    except Exception:
        hf_datasets_ok = False
    installed["datasets_hf"] = hf_datasets_ok

    free_disk_gb = None
    try:
        import psutil
        free_disk_gb = round(psutil.disk_usage(str(ROOT)).free / (1024 ** 3), 2)
    except Exception:
        pass

    free_vram_mb = None
    gpu_name = None
    try:
        out = subprocess.check_output(
            ["nvidia-smi", "--query-gpu=name,memory.free", "--format=csv,noheader,nounits"],
            text=True,
            timeout=5,
        ).strip()
        if out:
            parts = [p.strip() for p in out.splitlines()[0].split(",")]
            gpu_name = parts[0]
            free_vram_mb = int(float(parts[1]))
    except Exception:
        pass

    blockers: list[str] = []
    missing_pkgs = [p for p, ok in installed.items() if not ok]
    if missing_pkgs:
        blockers.append(f"Missing isolated QLoRA packages in current venv: {missing_pkgs}")
    if free_disk_gb is not None and free_disk_gb < float(qcfg.get("min_free_disk_gb", 30.0)):
        blockers.append(f"Free disk {free_disk_gb} GB < required {qcfg.get('min_free_disk_gb')} GB")
    if free_vram_mb is None:
        blockers.append("GPU VRAM probe unavailable")
    elif free_vram_mb < int(qcfg.get("min_free_vram_mb", 6000)):
        blockers.append(f"Free VRAM {free_vram_mb} MiB < required {qcfg.get('min_free_vram_mb')} MiB (stop Nikki GPU models first)")

    return {
        "ready": len(blockers) == 0,
        "recommended_env": "separate venv/WSL2 (do NOT install torch/peft/trl into Nikki's slim .venv)",
        "target_base_models": qcfg.get("target_base_models", []),
        "installed_packages": installed,
        "gpu_name": gpu_name,
        "free_vram_mb": free_vram_mb,
        "free_disk_gb": free_disk_gb,
        "gemma_finetuning_enabled": bool(policy.get("gemma_finetuning", {}).get("enabled_by_default", False)),
        "blockers": blockers,
    }


def _next_classifier_version(dataset_ver: str, registry: dict[str, Any]) -> str:
    prefix = f"dc-{dataset_ver}-en-r"
    nums = []
    for m in registry.get("models", []):
        v = str(m.get("model_version") or "")
        if v.startswith(prefix) and v[len(prefix):].isdigit():
            nums.append(int(v[len(prefix):]))
    return f"{prefix}{(max(nums) + 1) if nums else 1}"


def generate_report(registry: dict[str, Any], policy: dict[str, Any], dataset_ver: str, dataset_dir: Path) -> dict[str, Any]:
    val = validate_dataset_full(dataset_dir, policy)
    qlora = check_qlora_readiness(policy)
    latest_cls = [m for m in registry.get("models", []) if m.get("model_name") == "nikki_dialogue_act_classifier"]
    return {
        "generated_at": dc.utc_now_iso(),
        "dataset_version": dataset_ver,
        "dataset_gate": val,
        "registered_models_count": len(registry.get("models", [])),
        "active_approved": registry.get("active_approved", {}),
        "latest_classifier": latest_cls[-1] if latest_cls else None,
        "qlora_readiness": qlora,
        "gemma_finetuning_policy": policy.get("gemma_finetuning", {}),
    }


# --- CLI handlers ---

def cmd_status(args: argparse.Namespace) -> int:
    policy = load_policy()
    ver, ds_dir = resolve_dataset_dir(args.dataset)
    reg = load_registry()
    val = validate_dataset_full(ds_dir, policy)
    retrain = check_retrain_eligibility(ds_dir, policy, reg)
    qlora = check_qlora_readiness(policy)
    print(json.dumps({
        "dataset_version": ver,
        "dataset_ready": val["ready"],
        "class_counts": val["class_counts"],
        "dataset_errors": val["errors"],
        "dataset_warnings": val["warnings"],
        "retrain_eligibility": retrain,
        "registered_models": len(reg.get("models", [])),
        "active_approved": reg.get("active_approved", {}),
        "qlora_ready": qlora["ready"],
        "gemma_finetuning_enabled": qlora["gemma_finetuning_enabled"],
    }, indent=2))
    return 0


def cmd_validate_dataset(args: argparse.Namespace) -> int:
    policy = load_policy()
    _ver, ds_dir = resolve_dataset_dir(args.dataset)
    res = validate_dataset_full(ds_dir, policy)
    print(json.dumps(res, indent=2))
    return 0 if res["ready"] else 2


def cmd_check_gates(args: argparse.Namespace) -> int:
    policy = load_policy()
    ver, ds_dir = resolve_dataset_dir(args.dataset)
    reg = load_registry()
    val = validate_dataset_full(ds_dir, policy)
    retrain = check_retrain_eligibility(ds_dir, policy, reg, force=args.force)
    ready = val["ready"] and retrain["eligible"]
    print(json.dumps({
        "dataset_version": ver,
        "validation_ready": val["ready"],
        "retrain_eligible": retrain["eligible"],
        "retrain_reason": retrain["reason"],
        "errors": val["errors"],
        "warnings": val["warnings"],
        "overall_gate": "READY" if ready else "LOCKED",
    }, indent=2))
    return 0 if ready else 2


def cmd_train_classifier(args: argparse.Namespace) -> int:
    policy = load_policy()
    ver, ds_dir = resolve_dataset_dir(args.dataset)
    reg = load_registry()
    val = validate_dataset_full(ds_dir, policy)
    if not val["ready"]:
        print(json.dumps({"status": "blocked_validation", "errors": val["errors"]}, indent=2), file=sys.stderr)
        return 2
    retrain = check_retrain_eligibility(ds_dir, policy, reg, force=args.force)
    if not retrain["eligible"]:
        print(json.dumps({"status": "skipped_trigger", "reason": retrain["reason"]}, indent=2))
        return 0
    model_ver = _next_classifier_version(ver, reg) if args.version == "AUTO" else args.version
    out_dir = CLASSIFIER_ARTIFACTS / model_ver
    res = dc.train_and_evaluate(
        ds_dir,
        model_ver,
        out_dir,
        min_per_class=int(policy["classifier"]["min_approved_per_class"]),
        use_minilm=not args.no_minilm,
    )
    entry = register_candidate(
        res["manifest"],
        out_dir,
        dataset_dir=ds_dir,
        policy=policy,
        trigger_reason=retrain["reason"],
    )
    active_ver = (reg.get("active_approved") or {}).get("nikki_dialogue_act_classifier")
    baseline = next((m for m in reg.get("models", []) if m.get("model_version") == active_ver), None) if active_ver else None
    cmp_res = compare_model_entries(entry, baseline, policy)
    print(json.dumps({"registered": entry, "comparison": cmp_res}, indent=2))
    return 0


def cmd_evaluate_classifier(args: argparse.Namespace) -> int:
    _ver, ds_dir = resolve_dataset_dir(args.dataset)
    bundle, manifest = dc.load_artifact(Path(args.artifact))
    emb = dc.MiniLMEmbedder() if bundle["model_family"] == "minilm_ctx_lr" else None
    out = {"model_version": manifest.get("model_version"), "dataset": str(ds_dir)}
    for split_name in ("validation", "frozen_test", "fresh_unseen"):
        rows = dc.load_jsonl(ds_dir / f"{split_name}.jsonl")
        preds, probs, lat = dc._predict_rows(bundle, rows, embedder=emb)
        ev = dc.evaluate_predictions(rows, preds, probs)
        out[split_name] = {k: v for k, v in ev.items() if k != "misses"}
        out[split_name]["latency"] = lat
    print(json.dumps(out, indent=2))
    return 0


def cmd_run_qlora_experiment(_args: argparse.Namespace) -> int:
    policy = load_policy()
    readiness = check_qlora_readiness(policy)
    print(json.dumps({
        "step": "Step 5 — Isolated QLoRA Experiment",
        "readiness": readiness,
        "action_taken": "none_blocked_by_prerequisites" if not readiness["ready"] else "ready_for_isolated_spike",
    }, indent=2))
    return 2 if not readiness["ready"] else 0


def cmd_train_router(_args: argparse.Namespace) -> int:
    policy = load_policy()
    readiness = check_qlora_readiness(policy)
    print(json.dumps({
        "step": "Step 6 — Smaller Request Router (<=3B)",
        "blocked": True,
        "reason": "Requires completed Step 5 QLoRA round-trip spike, >=500 reviewed router examples, and isolated training env.",
        "qlora_readiness": readiness,
    }, indent=2))
    return 2


def cmd_evaluate_router(_args: argparse.Namespace) -> int:
    print(json.dumps({
        "step": "Step 6 — Router Evaluation Contract",
        "existing_evaluators": [
            "scripts/ai_route_eval.py",
            "scripts/router_eval.py",
            "scripts/conversation_benchmark.py",
        ],
        "note": "Run existing evaluators directly when Ollama router is active; no runtime config modified.",
    }, indent=2))
    return 0


def cmd_compare_models(args: argparse.Namespace) -> int:
    policy = load_policy()
    reg = load_registry()
    cand = next((m for m in reg.get("models", []) if m.get("model_version") == args.candidate), None)
    if cand is None:
        print(f"ERROR: candidate version {args.candidate!r} not in registry", file=sys.stderr)
        return 1
    base_ver = args.baseline or (reg.get("active_approved") or {}).get(cand["model_name"])
    base = next((m for m in reg.get("models", []) if m.get("model_version") == base_ver), None) if base_ver else None
    print(json.dumps(compare_model_entries(cand, base, policy), indent=2))
    return 0


def cmd_report(args: argparse.Namespace) -> int:
    policy = load_policy()
    ver, ds_dir = resolve_dataset_dir(args.dataset)
    reg = load_registry()
    rep = generate_report(reg, policy, ver, ds_dir)
    if args.out:
        _atomic_write_json(Path(args.out), rep)
    print(json.dumps(rep, indent=2))
    return 0


def cmd_run_eligible(args: argparse.Namespace) -> int:
    policy = load_policy()
    ver, ds_dir = resolve_dataset_dir(args.dataset)
    reg = load_registry()
    val = validate_dataset_full(ds_dir, policy)
    if not val["ready"]:
        print(json.dumps({"stage": "validate_dataset", "stopped": True, "errors": val["errors"]}, indent=2))
        return 2
    retrain = check_retrain_eligibility(ds_dir, policy, reg, force=args.force)
    if not retrain["eligible"]:
        print(json.dumps({"stage": "check_retrain_eligibility", "stopped": True, "reason": retrain["reason"]}, indent=2))
        return 0
    model_ver = _next_classifier_version(ver, reg)
    out_dir = CLASSIFIER_ARTIFACTS / model_ver
    res = dc.train_and_evaluate(
        ds_dir,
        model_ver,
        out_dir,
        min_per_class=int(policy["classifier"]["min_approved_per_class"]),
        use_minilm=not args.no_minilm,
    )
    entry = register_candidate(res["manifest"], out_dir, dataset_dir=ds_dir, policy=policy, trigger_reason=retrain["reason"])
    active_ver = (reg.get("active_approved") or {}).get("nikki_dialogue_act_classifier")
    baseline = next((m for m in reg.get("models", []) if m.get("model_version") == active_ver), None) if active_ver else None
    cmp_res = compare_model_entries(entry, baseline, policy)
    report_path = REPORTS_DIR / f"pipeline_run_{model_ver}.json"
    _atomic_write_json(report_path, {"dataset": val, "trigger": retrain, "registered": entry, "comparison": cmp_res})
    print(json.dumps({
        "stage": "complete_awaiting_owner_approval",
        "model_version": model_ver,
        "report": str(report_path),
        "recommendation": cmp_res["recommendation"],
        "deployment_status": entry["deployment_status"],
    }, indent=2))
    return 0


def cmd_register_artifact(args: argparse.Namespace) -> int:
    policy = load_policy()
    art_dir = Path(args.artifact)
    _bundle, manifest = dc.load_artifact(art_dir)
    ds_dir = Path(manifest["dataset_dir"])
    entry = register_candidate(manifest, art_dir, dataset_dir=ds_dir, policy=policy, trigger_reason=args.reason)
    print(json.dumps(entry, indent=2))
    return 0


def cmd_approve_model(args: argparse.Namespace) -> int:
    policy = load_policy()
    updated = approve_model_version(
        args.version,
        args.approved_by,
        policy=policy,
        allow_shadow_approval=args.allow_shadow_only,
    )
    print(json.dumps(updated, indent=2))
    return 0


def cmd_rollback(args: argparse.Namespace) -> int:
    res = rollback_model(args.model_name, args.approved_by)
    print(json.dumps(res, indent=2))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Nikki Conversation Intelligence automated training pipeline.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    def add_ds(p: argparse.ArgumentParser) -> None:
        p.add_argument("--dataset", default="latest")

    p_st = sub.add_parser("status")
    add_ds(p_st)
    p_st.set_defaults(func=cmd_status)

    p_val = sub.add_parser("validate-dataset")
    add_ds(p_val)
    p_val.set_defaults(func=cmd_validate_dataset)

    p_cg = sub.add_parser("check-gates")
    add_ds(p_cg)
    p_cg.add_argument("--force", action="store_true")
    p_cg.set_defaults(func=cmd_check_gates)

    p_tc = sub.add_parser("train-classifier")
    add_ds(p_tc)
    p_tc.add_argument("--version", default="AUTO")
    p_tc.add_argument("--force", action="store_true")
    p_tc.add_argument("--no-minilm", action="store_true")
    p_tc.set_defaults(func=cmd_train_classifier)

    p_ec = sub.add_parser("evaluate-classifier")
    p_ec.add_argument("--artifact", required=True)
    add_ds(p_ec)
    p_ec.set_defaults(func=cmd_evaluate_classifier)

    p_ql = sub.add_parser("run-qlora-experiment")
    p_ql.set_defaults(func=cmd_run_qlora_experiment)

    p_tr = sub.add_parser("train-router")
    p_tr.set_defaults(func=cmd_train_router)

    p_er = sub.add_parser("evaluate-router")
    p_er.set_defaults(func=cmd_evaluate_router)

    p_cm = sub.add_parser("compare-models")
    p_cm.add_argument("--candidate", required=True)
    p_cm.add_argument("--baseline", default="")
    p_cm.set_defaults(func=cmd_compare_models)

    p_rp = sub.add_parser("report")
    add_ds(p_rp)
    p_rp.add_argument("--out", default="")
    p_rp.set_defaults(func=cmd_report)

    p_re = sub.add_parser("run-eligible")
    add_ds(p_re)
    p_re.add_argument("--force", action="store_true")
    p_re.add_argument("--no-minilm", action="store_true")
    p_re.set_defaults(func=cmd_run_eligible)

    p_rg = sub.add_parser("register-artifact")
    p_rg.add_argument("--artifact", required=True)
    p_rg.add_argument("--reason", default="manual_register_existing_candidate")
    p_rg.set_defaults(func=cmd_register_artifact)

    p_ap = sub.add_parser("approve-model")
    p_ap.add_argument("--version", required=True)
    p_ap.add_argument("--approved-by", required=True)
    p_ap.add_argument("--allow-shadow-only", action="store_true")
    p_ap.set_defaults(func=cmd_approve_model)

    p_rb = sub.add_parser("rollback")
    p_rb.add_argument("--model-name", default="nikki_dialogue_act_classifier")
    p_rb.add_argument("--approved-by", required=True)
    p_rb.set_defaults(func=cmd_rollback)

    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())

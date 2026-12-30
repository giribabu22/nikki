"""Agent S2-inspired hierarchical planning & privacy-first model-tier router (Phase E).

Routes trivial/verified tasks to zero-LLM deterministic execution, keeps
sensitive tasks strictly local (never escalating to cloud even when opted in),
and builds structured hierarchical plans with dependencies, preconditions,
postconditions, and per-subtask model tiers on top of `HostOrchestrator`.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from enum import Enum
from typing import Optional

from nikki.agent.desktop_orchestrator import HostOrchestrator

_TRIVIAL_RE = re.compile(
    r"^\s*(?:please\s+)?(?:open|launch|start|close|quit|focus|switch\s+to|minimi[sz]e|maximi[sz]e|restore)\s+\w+(?:\s+app)?\s*[.?!]*$",
    re.IGNORECASE,
)
_COMPLEX_RE = re.compile(
    r"\b(?:village|scene|landscape|report|presentation|spreadsheet|chart|formula|"
    r"research|compare|multiple|workflow|across|summarize|draft|format|table)\b",
    re.IGNORECASE,
)
_SENSITIVE_RE = re.compile(
    r"\b(?:password|passwd|otp|2fa|mfa|cvv|card\s+number|bank|banking|tax|"
    r"salary|aadhaar|ssn|private|incognito|secret|token|credential)\b",
    re.IGNORECASE,
)


class ModelTier(str, Enum):
    DETERMINISTIC = "deterministic"
    LOCAL_FAST = "local_fast"
    LOCAL_STRONG = "local_strong"
    CLOUD_OPT_IN = "cloud_opt_in"


@dataclass(frozen=True)
class RoutingDecision:
    tier: ModelTier
    complexity: str  # "trivial", "simple", "moderate", "complex"
    is_sensitive: bool
    reason: str


@dataclass(frozen=True)
class HierarchicalNode:
    id: str
    objective: str
    app: str
    domain: str
    depends_on: tuple[str, ...]
    preconditions: tuple[str, ...]
    postconditions: tuple[str, ...]
    tier: ModelTier


@dataclass(frozen=True)
class HierarchicalPlan:
    goal: str
    complexity: str
    is_cross_app: bool
    nodes: tuple[HierarchicalNode, ...]


def classify_task_complexity(
    goal: str,
    *,
    is_cross_app: bool = False,
    requires_visual_reasoning: bool = False,
    step_count_hint: int = 1,
) -> str:
    text = str(goal or "").strip()
    if not text or (_TRIVIAL_RE.fullmatch(text) and not is_cross_app and step_count_hint <= 1):
        return "trivial"
    if is_cross_app or requires_visual_reasoning or step_count_hint >= 6 or _COMPLEX_RE.search(text):
        return "complex"
    if step_count_hint >= 3 or re.search(r"\b(?:and|then|after|also)\b", text, re.IGNORECASE):
        return "moderate"
    return "simple"


def select_model_tier(
    goal: str,
    *,
    has_local_fast: bool = True,
    has_local_strong: bool = False,
    cloud_opt_in: bool = False,
    is_sensitive: Optional[bool] = None,
    matched_workflow: bool = False,
    is_cross_app: bool = False,
    requires_visual_reasoning: bool = False,
    step_count_hint: int = 1,
) -> RoutingDecision:
    """Choose the lightest safe model tier; sensitive tasks NEVER leave the device."""
    sensitive = bool(_SENSITIVE_RE.search(str(goal or ""))) if is_sensitive is None else bool(is_sensitive)
    complexity = classify_task_complexity(
        goal,
        is_cross_app=is_cross_app,
        requires_visual_reasoning=requires_visual_reasoning,
        step_count_hint=step_count_hint,
    )
    if matched_workflow:
        return RoutingDecision(ModelTier.DETERMINISTIC, complexity, sensitive, "Verified workflow replay requires no planner LLM.")
    if complexity == "trivial":
        return RoutingDecision(ModelTier.DETERMINISTIC, complexity, sensitive, "Single-step deterministic desktop request.")
    if complexity in ("complex", "moderate"):
        if sensitive:
            if has_local_strong:
                return RoutingDecision(ModelTier.LOCAL_STRONG, complexity, True, "Sensitive task kept on stronger local model.")
            return RoutingDecision(ModelTier.LOCAL_FAST, complexity, True, "Sensitive task kept local (cloud blocked).")
        if complexity == "complex" and cloud_opt_in:
            return RoutingDecision(ModelTier.CLOUD_OPT_IN, complexity, False, "Complex non-sensitive task escalated with explicit cloud opt-in.")
        if has_local_strong:
            return RoutingDecision(ModelTier.LOCAL_STRONG, complexity, False, "Multi-step task routed to stronger local model.")
    if has_local_fast:
        return RoutingDecision(ModelTier.LOCAL_FAST, complexity, sensitive, "Handled by fast local model.")
    return RoutingDecision(ModelTier.DETERMINISTIC, complexity, sensitive, "No model available; deterministic skills only.")


def build_hierarchical_plan(
    goal: str,
    *,
    has_local_fast: bool = True,
    has_local_strong: bool = False,
    cloud_opt_in: bool = False,
    is_sensitive: Optional[bool] = None,
) -> HierarchicalPlan:
    """Build a multi-level task plan combining HostOrchestrator with per-node model tiers."""
    orch = HostOrchestrator(goal)
    cross_app = orch.is_cross_app()
    sensitive = bool(_SENSITIVE_RE.search(str(goal or ""))) if is_sensitive is None else bool(is_sensitive)
    nodes: list[HierarchicalNode] = []
    for sub in orch.subtasks:
        decision = select_model_tier(
            sub.brief,
            has_local_fast=has_local_fast,
            has_local_strong=has_local_strong,
            cloud_opt_in=cloud_opt_in,
            is_sensitive=sensitive,
            is_cross_app=False,
        )
        pre = (f"app_ready:{sub.app}",) + tuple(f"done:{dep}" for dep in sub.depends_on)
        post = (f"verified:{sub.id}",)
        nodes.append(
            HierarchicalNode(
                id=sub.id,
                objective=sub.brief,
                app=sub.app,
                domain=sub.domain,
                depends_on=sub.depends_on,
                preconditions=pre,
                postconditions=post,
                tier=decision.tier,
            )
        )
    overall = classify_task_complexity(goal, is_cross_app=cross_app, step_count_hint=len(nodes))
    return HierarchicalPlan(
        goal=str(goal or "").strip(),
        complexity=overall,
        is_cross_app=cross_app,
        nodes=tuple(nodes),
    )

"""Hybrid visual grounding & dynamic UI target recovery (Phase D).

Enforces Nikki's perception priority order without requiring any heavy vision
dependency or replacing Windows UI Automation:
    1. Native UIA (`uia`)
    2. Application-specific APIs (`app_api`)
    3. Win32 window/control info (`win32`)
    4. Windows OCR / structured screen parsing (`ocr`)
    5. Optional vision-model detections (`vision_model`)

Safety invariants:
  - Protected/password/secret elements never expose labels.
  - Lower-trust sources (OCR, vision) never override overlapping UIA elements.
  - Dynamic relocation fails closed on ambiguous, missing, or protected targets
    and flags `needs_reauth=True` whenever drift exceeds `max_drift_px` or the
    grounding source/role changes.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from typing import Any, Mapping, Optional, Protocol

PERCEPTION_ORDER: tuple[str, ...] = ("uia", "app_api", "win32", "ocr", "vision_model")
_SOURCE_RANK: dict[str, int] = {name: idx for idx, name in enumerate(PERCEPTION_ORDER)}
DEFAULT_MIN_UIA_CONTROLS = 2
DEFAULT_MAX_DRIFT_PX = 64.0
DEFAULT_DEDUP_IOU = 0.70

_SECRET_LABEL_RE = re.compile(
    r"\b(?:password|passwd|pwd|otp|cvv|cvc|pin|token|secret|security\s+code|api[_ -]?key|credit\s+card)\b",
    re.IGNORECASE,
)

# Structured evaluation of optional local vision grounders (zero mandatory bundling).
VISION_MODEL_EVALUATION: tuple[dict[str, Any], ...] = (
    {
        "name": "Windows OCR (built-in nikki-ctl)",
        "license": "OS built-in",
        "disk_mb": 0,
        "vram_gb": "0 (CPU)",
        "ram_gb": "<0.1",
        "latency_note": "Sub-second local region/window OCR",
        "offline": True,
        "windows_support": "Native",
        "bundle_default": True,
    },
    {
        "name": "OmniParser V2 (icon_detect_v3 + Florence-2 caption)",
        "license": "MIT (icon_detect_v3 & captioning; AVOID legacy AGPL-3.0 YOLO weights)",
        "disk_mb": 1200,
        "vram_gb": "2-4 GB GPU (CPU slower)",
        "ram_gb": "4-8",
        "latency_note": "~0.8 s RTX 4090 / ~0.8-1.5 s consumer GPU / multi-second CPU",
        "offline": True,
        "windows_support": "PyTorch / OpenVINO",
        "bundle_default": False,
    },
    {
        "name": "UI-TARS-2B-SFT (Q4_K_M GGUF, optional pack)",
        "pack_id": "ui-tars-2b-q4",
        "license": "Apache-2.0",
        "disk_mb": 1600,
        "vram_gb": "0-2.5 GB (CPU/GPU GGUF)",
        "ram_gb": "1.5-2.5",
        "latency_note": "Opt-in fallback only when UIA is sparse and OCR misses",
        "offline": True,
        "windows_support": "Ollama / llama.cpp GGUF",
        "bundle_default": False,
    },
    {
        "name": "Qwen2-VL-2B-Instruct (Q4_K_M GGUF, optional pack)",
        "pack_id": "qwen2-vl-2b-q4",
        "license": "Apache-2.0",
        "disk_mb": 1500,
        "vram_gb": "0-2.5 GB (CPU/GPU GGUF)",
        "ram_gb": "1.5-2.5",
        "latency_note": "Opt-in fallback only when UIA is sparse and OCR misses",
        "offline": True,
        "windows_support": "Ollama / llama.cpp GGUF",
        "bundle_default": False,
    },
    {
        "name": "Qwen2.5-VL-3B-Instruct (excluded from default packs)",
        "pack_id": None,
        "license": "Qwen Research License Agreement (restrictive; NOT Apache-2.0)",
        "disk_mb": 2200,
        "vram_gb": "2-4 GB",
        "ram_gb": "2.5-4",
        "latency_note": "Documented only; excluded from installable packs due to license",
        "offline": True,
        "windows_support": "Transformers / safetensors",
        "bundle_default": False,
    },
    {
        "name": "UI-TARS-1.5-7B",
        "license": "Apache-2.0",
        "disk_mb": 15000,
        "vram_gb": "14-16 GB FP16 / 7-8 GB INT8 / 4-5 GB Q4_K",
        "ram_gb": "16 min / 32 recommended",
        "latency_note": "Multi-second per step on consumer GPUs (System-2 reasoning tokens)",
        "offline": True,
        "windows_support": "Local inference server / GGUF",
        "bundle_default": False,
    },
)


class OptionalVisionGrounder(Protocol):
    """Protocol for opt-in local vision detectors (e.g. OmniParser V2 / UI-TARS)."""

    def detect(self, image_bytes: bytes, *, width: int, height: int) -> list[Mapping[str, Any]]: ...


@dataclass(frozen=True)
class VisualElement:
    id: str
    source: str
    role: str
    label: str
    bbox: tuple[int, int, int, int]
    confidence: float = 1.0
    enabled: bool = True
    is_protected: bool = False

    @property
    def center(self) -> tuple[int, int]:
        l, t, r, b = self.bbox
        return ((l + r) // 2, (t + b) // 2)

    @property
    def area(self) -> int:
        l, t, r, b = self.bbox
        return max(0, r - l) * max(0, b - t)


@dataclass(frozen=True)
class ScreenRepresentation:
    hwnd: int
    sources_used: tuple[str, ...]
    elements: tuple[VisualElement, ...]
    used_fallback: bool = False
    diagnostics: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class RelocationResult:
    status: str  # "unchanged", "relocated", "ambiguous", "missing", "protected"
    target: Optional[VisualElement] = None
    drift_px: float = 0.0
    needs_reauth: bool = False
    reason: str = ""


def _parse_bbox(raw: Any) -> Optional[tuple[int, int, int, int]]:
    if not isinstance(raw, (list, tuple)) or len(raw) != 4:
        return None
    try:
        l, t, r, b = (int(v) for v in raw)
    except (TypeError, ValueError):
        return None
    if r <= l or b <= t:
        return None
    if any(abs(v) > 100_000 for v in (l, t, r, b)):
        return None
    return (l, t, r, b)


def _iou(a: tuple[int, int, int, int], b: tuple[int, int, int, int]) -> float:
    al, at, ar, ab = a
    bl, bt, br, bb = b
    il, it = max(al, bl), max(at, bt)
    ir, ib = min(ar, br), min(ab, bb)
    inter = max(0, ir - il) * max(0, ib - it)
    if inter == 0:
        return 0.0
    union = max(0, ar - al) * max(0, ab - at) + max(0, br - bl) * max(0, bb - bt) - inter
    return inter / union if union > 0 else 0.0


def _clean_label(raw: Any, is_protected: bool) -> tuple[str, bool]:
    text = " ".join(str(raw or "").split())[:120]
    protected = bool(is_protected) or bool(_SECRET_LABEL_RE.search(text))
    return ("" if protected else text), protected


def _norm_elements(
    items: Any,
    source: str,
    *,
    default_conf: float,
    start_idx: int,
) -> list[VisualElement]:
    out: list[VisualElement] = []
    if not isinstance(items, (list, tuple)):
        return out
    idx = start_idx
    for raw in items:
        if not isinstance(raw, Mapping):
            continue
        bbox = _parse_bbox(raw.get("rect") or raw.get("bbox"))
        if bbox is None:
            continue
        is_pw = bool(raw.get("is_protected") or raw.get("is_password"))
        label, protected = _clean_label(
            raw.get("name") or raw.get("label") or raw.get("text") or "",
            is_pw,
        )
        role = str(raw.get("role") or raw.get("control_type") or ("text" if source == "ocr" else "ctrl")).strip().lower()
        try:
            conf = float(raw.get("confidence", default_conf))
        except (TypeError, ValueError):
            conf = default_conf
        conf = max(0.0, min(1.0, conf))
        eid = str(raw.get("id") or f"{source}_{idx}")
        idx += 1
        out.append(
            VisualElement(
                id=eid,
                source=source,
                role=role,
                label=label,
                bbox=bbox,
                confidence=conf,
                enabled=raw.get("enabled", raw.get("is_enabled", True)) is not False,
                is_protected=protected,
            )
        )
    return out


def _center_drift(a: tuple[int, int], b: tuple[int, int]) -> float:
    return round(math.hypot(a[0] - b[0], a[1] - b[1]), 2)


def build_screen_representation(
    scene: Mapping[str, Any] | None,
    *,
    app_api_elements: tuple[Mapping[str, Any], ...] | list[Mapping[str, Any]] = (),
    win32_elements: tuple[Mapping[str, Any], ...] | list[Mapping[str, Any]] = (),
    ocr_boxes: tuple[Mapping[str, Any], ...] | list[Mapping[str, Any]] = (),
    vision_boxes: tuple[Mapping[str, Any], ...] | list[Mapping[str, Any]] = (),
    min_uia_controls: int = DEFAULT_MIN_UIA_CONTROLS,
    allow_vision_fallback: bool = False,
    dedup_iou: float = DEFAULT_DEDUP_IOU,
) -> ScreenRepresentation:
    """Merge perception layers in strict reliability order (`uia` -> `app_api` -> `win32` -> `ocr` -> `vision_model`)."""
    data = scene if isinstance(scene, Mapping) else {}
    win = data.get("active_window") or data.get("window") or {}
    hwnd = int(win.get("hwnd") or 0) if isinstance(win, Mapping) else 0

    uia_items = _norm_elements(data.get("elements") or data.get("controls") or (), "uia", default_conf=1.0, start_idx=1)
    api_items = _norm_elements(app_api_elements, "app_api", default_conf=0.98, start_idx=1)
    win32_items = _norm_elements(win32_elements, "win32", default_conf=0.90, start_idx=1)

    usable_structured = sum(1 for e in (*uia_items, *api_items) if e.enabled and not e.is_protected)
    need_fallback = usable_structured < max(0, int(min_uia_controls))

    ocr_items: list[VisualElement] = []
    vision_items: list[VisualElement] = []
    if need_fallback or (allow_vision_fallback and not usable_structured):
        ocr_items = _norm_elements(ocr_boxes or data.get("ocr_boxes") or (), "ocr", default_conf=0.80, start_idx=1)
    if allow_vision_fallback and need_fallback:
        vision_items = _norm_elements(vision_boxes or data.get("detections") or (), "vision_model", default_conf=0.65, start_idx=1)

    merged: list[VisualElement] = []
    sources_used: list[str] = []
    for source_name, batch in (
        ("uia", uia_items),
        ("app_api", api_items),
        ("win32", win32_items),
        ("ocr", ocr_items),
        ("vision_model", vision_items),
    ):
        kept_any = False
        for item in batch:
            # Higher-priority layer always wins when boxes overlap substantially.
            if any(_SOURCE_RANK[existing.source] < _SOURCE_RANK[item.source] and _iou(existing.bbox, item.bbox) >= dedup_iou for existing in merged):
                continue
            merged.append(item)
            kept_any = True
        if kept_any:
            sources_used.append(source_name)

    return ScreenRepresentation(
        hwnd=hwnd,
        sources_used=tuple(sources_used),
        elements=tuple(merged),
        used_fallback=bool(need_fallback and ("ocr" in sources_used or "vision_model" in sources_used)),
        diagnostics={
            "uia_count": len(uia_items),
            "app_api_count": len(api_items),
            "win32_count": len(win32_items),
            "ocr_count": len(ocr_items),
            "vision_count": len(vision_items),
            "need_fallback": need_fallback,
        },
    )


def verify_or_relocate_target(
    expected: VisualElement,
    fresh: ScreenRepresentation,
    *,
    max_drift_px: float = DEFAULT_MAX_DRIFT_PX,
) -> RelocationResult:
    """Conservatively verify or relocate `expected` on a fresh observation.

    Never blindly reuses stale coordinates; fails closed when protected, missing,
    or ambiguous, and requires re-authorization when drift exceeds `max_drift_px`
    or grounding source/role changes.
    """
    if expected.is_protected:
        return RelocationResult("protected", None, 0.0, False, "Protected target cannot be relocated automatically.")

    norm_label = expected.label.strip().lower()
    if not norm_label:
        return RelocationResult("missing", None, 0.0, False, "Cannot safely relocate an unlabeled target.")

    matches = [
        elem for elem in fresh.elements
        if elem.label.strip().lower() == norm_label and elem.enabled
    ]
    if not matches:
        return RelocationResult("missing", None, 0.0, False, f"Target '{expected.label}' not found in fresh observation.")

    if any(m.is_protected for m in matches):
        return RelocationResult("protected", None, 0.0, False, "Matched target is protected.")

    # Prefer exact role matches; only widen if zero exact-role matches exist.
    same_role = [m for m in matches if m.role == expected.role]
    candidates = same_role or matches
    if len(candidates) > 1:
        return RelocationResult(
            "ambiguous",
            None,
            0.0,
            False,
            f"Found {len(candidates)} matching elements for '{expected.label}'; refusing to guess.",
        )

    best = candidates[0]
    drift = _center_drift(expected.center, best.center)
    source_degraded = _SOURCE_RANK.get(best.source, 99) > _SOURCE_RANK.get(expected.source, 99)
    role_changed = best.role != expected.role

    if best.bbox == expected.bbox and not source_degraded and not role_changed:
        return RelocationResult("unchanged", best, 0.0, False, "Target unchanged.")

    needs_reauth = bool(drift > float(max_drift_px) or source_degraded or role_changed)
    reason = (
        f"Target moved {drift:.1f}px"
        + (" (source degraded)" if source_degraded else "")
        + (" (role changed)" if role_changed else "")
        + (" — re-authorization required." if needs_reauth else " within safe drift.")
    )
    return RelocationResult("relocated", best, drift, needs_reauth, reason)


def should_escalate_to_tier3(
    screen: Optional[ScreenRepresentation],
    *,
    query: str = "",
    ocr_matched: bool = False,
    pack_enabled: Optional[bool] = None,
    cloud_escalate: Optional[bool] = None,
) -> tuple[bool, str]:
    """Return `(should_run, mode)` for opt-in Tier 3 visual grounding.

    Triggers ONLY when UIA/structured controls are sparse, OCR misses, and
    the user explicitly enabled the local VLM pack or cloud escalation.
    """
    from nikki.agent import vlm_pack

    if screen is None or not bool(screen.diagnostics.get("need_fallback", False)):
        return False, "uia_sufficient"
    if ocr_matched:
        return False, "ocr_hit"
    wanted = " ".join(str(query or "").split()).casefold()
    if wanted:
        for elem in screen.elements:
            if elem.source == "ocr" and elem.enabled and not elem.is_protected:
                if wanted in elem.label.casefold():
                    return False, "ocr_hit"
    local_on = vlm_pack.env_pack_enabled() if pack_enabled is None else bool(pack_enabled)
    cloud_on = vlm_pack.env_cloud_escalate_enabled() if cloud_escalate is None else bool(cloud_escalate)
    if local_on:
        return True, "local_vlm"
    if cloud_on:
        return True, "cloud"
    return False, "disabled"


def run_tier3_grounding(
    image_bytes: bytes,
    *,
    width: int,
    height: int,
    query: str = "",
    screen: Optional[ScreenRepresentation] = None,
    ocr_matched: bool = False,
    grounder: Optional[Any] = None,
    cloud_grounder: Optional[Any] = None,
    pack_enabled: Optional[bool] = None,
    cloud_escalate: Optional[bool] = None,
) -> list[dict[str, Any]]:
    """Run opt-in Tier 3 visual grounding and sanitize detections.

    Allocates zero extra model memory when disabled or when UIA/OCR succeeds.
    """
    should_run, mode = should_escalate_to_tier3(
        screen,
        query=query,
        ocr_matched=ocr_matched,
        pack_enabled=pack_enabled,
        cloud_escalate=cloud_escalate,
    )
    if not should_run or not image_bytes or width <= 0 or height <= 0:
        return []
    chosen = grounder if mode == "local_vlm" else cloud_grounder
    if chosen is None:
        if mode != "local_vlm":
            return []
        from nikki.agent import vlm_pack

        chosen = vlm_pack.OllamaLocalVlmGrounder()
    try:
        raw_items = chosen.detect(image_bytes, width=int(width), height=int(height), query=query)
    except TypeError:
        raw_items = chosen.detect(image_bytes, width=int(width), height=int(height))
    out: list[dict[str, Any]] = []
    for raw in raw_items or ():
        if not isinstance(raw, Mapping):
            continue
        bbox = _parse_bbox(raw.get("bbox") or raw.get("rect"))
        if bbox is None:
            continue
        label, protected = _clean_label(raw.get("label") or raw.get("name") or raw.get("text") or "", bool(raw.get("is_protected")))
        if protected or not label:
            continue
        try:
            conf = max(0.0, min(1.0, float(raw.get("confidence", 0.5))))
        except (TypeError, ValueError):
            conf = 0.5
        out.append({
            "label": label,
            "bbox": list(bbox),
            "confidence": conf,
            "role": str(raw.get("role") or "icon").strip().lower(),
            "source": "vision_model",
        })
    return out


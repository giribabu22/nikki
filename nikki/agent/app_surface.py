from __future__ import annotations

import re
from typing import Any, Iterable, Mapping, Optional

from nikki.agent.schemas import ToolOutcome
from nikki.automation import ui_policy

ROLE_WORDS = {
    "btn": "button", "edit": "text box", "combo": "dropdown", "link": "link", "chk": "checkbox", "rad": "option",
    "tab": "tab", "menu": "menu", "item": "item", "doc": "text area", "text": "text", "slider": "slider",
    "spin": "number box", "table": "table", "list": "list", "tree": "tree", "group": "area", "menubar": "menu bar",
    "tabgroup": "tabs",
}
STATE_WORDS = {
    "on": "on", "off": "off", "indeterminate": "partly on", "partial": "partly on",
    "selected": "selected", "expanded": "open", "collapsed": "closed",
}
SAME_STATE = {
    "checked": "on", "on": "on", "unchecked": "off", "off": "off", "selected": "selected",
    "expanded": "expanded", "collapsed": "collapsed",
}
COMMAND_ROLES = frozenset({"btn", "link", "menu", "ctrl"})
SHELL_STEMS = frozenset({
    "cmd", "powershell", "pwsh", "windowsterminal", "wt", "conhost", "openconsole", "bash", "sh", "wsl", "mintty",
    "powershell_ise", "putty", "alacritty", "wezterm-gui",
})
_CONTAINERS = frozenset({"group", "list", "tree", "table", "tabgroup", "menubar"})
_TEXT_ROLES = frozenset({"edit", "doc", "combo", "spin"})
_PRESSABLE = frozenset({"inv", "tog", "sel", "exp"})
_ON_WORDS = frozenset({"on", "yes", "true", "checked", "check", "enable", "enabled", "tick", "ticked"})
_OFF_WORDS = frozenset({"off", "no", "false", "unchecked", "uncheck", "disable", "disabled", "untick", "unticked"})
_NUMBER_RE = re.compile(r"-?\d+(?:\.\d+)?")
_ACCOUNT_RE = re.compile(r"\b(?:signed in as|account manager for|logged in as|profile of)\b", re.IGNORECASE)
_SCROLLBAR_RE = re.compile(r"^(?:vertical|horizontal)\s+(?:small|large)\s+(?:increase|decrease)$|^(?:line|page|column) (?:up|down|left|right)$", re.IGNORECASE)
_TITLE_BAR_RE = re.compile(r"^(?:minimi[sz]e|maximi[sz]e|restore(?: down)?|close|system)$", re.IGNORECASE)
_CAMEL_RE = re.compile(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+")

DESIRED_VERBS = {
    "checked": "on", "unchecked": "off", "selected": "select", "expanded": "expand", "collapsed": "collapse",
}
CLICK_WAYS = {
    "": "click", "click": "click", "single": "click", "left": "click", "double": "double_click",
    "double_click": "double_click", "right": "right_click", "right_click": "right_click", "open": "open",
    "hover": "hover",
}
_DID = {
    "click": "Clicked", "double_click": "Double-clicked", "right_click": "Right-clicked", "hover": "Pointed at",
    "open": "Opened", "focus": "Moved to", "type": "Typed into", "toggle": "Switched", "on": "Turned on",
    "off": "Turned off", "select": "Selected", "expand": "Opened", "collapse": "Closed", "choose": "Set",
    "set": "Set", "scroll": "Scrolled", "drag": "Dragged",
}
_PROBLEMS = {
    "control_not_found": "I couldn't find that in the window.",
    "control_disabled": "That's greyed out right now.",
    "control_covered": "Something is covering that, so I couldn't press it.",
    "stale_target": "That changed before I could use it.",
    "target_not_cached": "The window changed, so I need to look at it again.",
    "protected_field": "That's a private field, so I leave it to you.",
    "blocked_window": "That window is off limits for me.",
    "uia_error": "That app isn't answering right now.",
    "sidecar_timeout": "That app isn't answering right now.",
}


class Look:
    def __init__(self, scene: Mapping[str, Any]) -> None:
        self.window = dict(scene.get("window") or {})
        self.surfaces = [dict(s) for s in scene.get("surfaces") or () if isinstance(s, Mapping)]
        self.nodes = [dict(n) for n in scene.get("nodes") or () if isinstance(n, Mapping) and n.get("id")]
        self.total = max(int(scene.get("total") or 0), len(self.nodes))
        self.busy = scene.get("busy") is True or scene.get("settled") is False
        self.sparse = scene.get("is_sparse") is True
        self.hidden_dialog = bool(scene.get("refused_dialog"))
        self.by_id = {str(n["id"]): n for n in self.nodes}
        self.ocr_lines: list[dict[str, Any]] = [
            dict(item) for item in (scene.get("ocr_lines") or ()) if isinstance(item, Mapping)
        ]

    @property
    def hwnd(self) -> int:
        return int(self.window.get("hwnd") or 0)

    @property
    def pid(self) -> int:
        return int(self.window.get("pid") or 0)

    @property
    def title(self) -> str:
        return str(self.window.get("title") or "")

    @property
    def process(self) -> str:
        return str(self.window.get("process") or self.window.get("process_name") or "")

    @property
    def app(self) -> str:
        return app_name(self.window)

    def dialogs(self) -> list[dict]:
        return [s for s in self.surfaces if s.get("kind") != "main"]

    def in_the_way(self) -> list[dict]:
        popups = [s for s in self.surfaces if s.get("kind") == "popup"]
        if popups:
            return popups
        main = next((s for s in self.surfaces if s.get("kind") == "main"), {})
        return self.dialogs() if main.get("enabled") is False else []

    def surface_of(self, node: Mapping[str, Any]) -> dict:
        for surface in self.surfaces:
            if surface.get("hwnd") == node.get("surface"):
                return surface
        return {}

    def shape(self) -> tuple:
        return (
            tuple((s.get("hwnd"), s.get("title")) for s in self.surfaces),
            tuple((n.get("role"), n.get("name"), n.get("state"), n.get("is_enabled"), n.get("has_value")) for n in self.nodes),
        )


def stem(window: Mapping[str, Any]) -> str:
    raw = str(window.get("process") or window.get("process_name") or "")
    return raw.lower().removesuffix(".exe").strip()


def app_name(window: Mapping[str, Any]) -> str:
    key = stem(window)
    known = {"mspaint": "Paint", **ui_policy.FRIENDLY_NAMES}
    if key in known:
        return known[key]
    title = str(window.get("title") or "")
    if key in ("", ui_policy.FRAME_HOST_STEM):
        return title.rsplit(" - ", 1)[-1].strip()[:40] or "that window"
    tail = title.rsplit(" - ", 1)[-1].strip() if " - " in title else ""
    if tail and tail.lower().replace(" ", "").startswith(key[:4]):
        return tail[:40]
    return key.replace("_", " ").replace("-", " ").title()


def window_words(window: Mapping[str, Any]) -> str:
    if stem(window) == "notepad":
        return "Notepad"
    return ui_policy.scrub_text(str(window.get("title") or ""))[:80] or app_name(window)


def role_words(role: str) -> str:
    return ROLE_WORDS.get(role, "control")


def shown_name(node: Mapping[str, Any], window: Mapping[str, Any]) -> Optional[str]:
    if node.get("is_protected"):
        return "private box"
    title, process = str(window.get("title") or ""), stem(window)
    name = ui_policy.visible_name(dict(node), title, process)
    if name is None:
        return None
    name = " ".join(name.split())
    if _ACCOUNT_RE.search(name):
        return "Account"
    if name:
        return name
    near = " ".join(ui_policy.scrub_text(str(node.get("near") or ""), title).split())[:40]
    if near:
        return f"next to {near}"
    inner = str(node.get("automation_id") or "")
    return " ".join(_CAMEL_RE.findall(inner))[:40] if inner.isascii() and inner.isalpha() and len(inner) > 3 else ""


def _is_frame_part(look: "Look", node: Mapping[str, Any]) -> bool:
    name, rect, frame = str(node.get("name") or "").strip(), node.get("rect"), look.surface_of(node).get("rect")
    if _SCROLLBAR_RE.match(name):
        return True
    if not _TITLE_BAR_RE.match(name) or look.surface_of(node).get("kind") != "main":
        return False
    if not (isinstance(rect, (list, tuple)) and isinstance(frame, (list, tuple)) and len(rect) == len(frame) == 4):
        return False
    return rect[1] - frame[1] <= 24 and (frame[2] - rect[2] <= 240 or name.lower() == "system")


def control_facts(node: Mapping[str, Any]) -> list[str]:
    role, facts = str(node.get("role") or ""), []
    state = STATE_WORDS.get(str(node.get("state") or ""))
    if state:
        facts.append(state)
    if node.get("has_focus"):
        facts.append("cursor is here")
    if role in ("edit", "doc") and not node.get("is_protected"):
        facts.append("has text" if node.get("has_value") else "empty")
    if node.get("is_enabled") is False:
        facts.append("greyed out")
    if node.get("is_protected"):
        facts.append("off limits")
    return facts


def control_words(node: Mapping[str, Any], window: Mapping[str, Any]) -> Optional[str]:
    name = shown_name(node, window)
    if name is None:
        return None
    role, facts = str(node.get("role") or ""), control_facts(node)
    if not name and not facts and role not in _TEXT_ROLES:
        return None
    shown = f'"{name}"' if name and not name.startswith("next to ") else name
    words = " ".join(part for part in (role_words(role), shown) if part)
    return f"{words} ({', '.join(facts)})" if facts else words


def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"[^\W_]+", str(text or "").lower()) if len(w) > 1}


def _inside(inner: Any, outer: Any) -> bool:
    if not (isinstance(inner, (list, tuple)) and isinstance(outer, (list, tuple)) and len(inner) == len(outer) == 4):
        return False
    return outer[0] <= inner[0] and outer[1] <= inner[1] and inner[2] <= outer[2] and inner[3] <= outer[3]


def _area(rect: Any) -> float:
    if not isinstance(rect, (list, tuple)) or len(rect) != 4:
        return 0.0
    return max(0.0, float(rect[2] - rect[0])) * max(0.0, float(rect[3] - rect[1]))


def usable(look: Look) -> list[dict]:
    working: dict[tuple, int] = {}
    for node in look.nodes:
        name = str(node.get("name") or "").strip().lower()
        if name and node.get("role") in ("btn", "rad", "chk", "tab", "menu", "link") and _PRESSABLE & set(node.get("actions") or ()):
            working[(node.get("surface"), name)] = 1
    out = []
    for node in look.nodes:
        role = str(node.get("role") or "")
        name = str(node.get("name") or "").strip().lower()
        if role in _CONTAINERS and not (_PRESSABLE & set(node.get("actions") or ())):
            continue
        if role in ("item", "text", "ctrl") and (node.get("surface"), name) in working:
            continue
        if _is_frame_part(look, node):
            continue
        out.append(node)
    return out


def _weight(look: Look, node: Mapping[str, Any], wanted: set[str]) -> float:
    score = 0.0
    if look.surface_of(node).get("kind") not in (None, "main"):
        score += 40
    if node.get("has_focus"):
        score += 20
    if node.get("role") in _TEXT_ROLES:
        score += 12
    if _PRESSABLE & set(node.get("actions") or ()):
        score += 8
    if node.get("role") == "text":
        score -= 4
    if node.get("is_enabled") is False:
        score -= 3
    if wanted & _words(node.get("name") or ""):
        score += 30
    return score


def worth_showing(look: Look, about: str = "", limit: int = 90) -> list[dict]:
    controls = usable(look)
    front = {s.get("hwnd") for s in look.in_the_way()}
    if front:
        controls = [n for n in controls if n.get("surface") in front] or controls
    if len(controls) > limit:
        wanted = _words(about)
        ranked = sorted(range(len(controls)), key=lambda i: (-_weight(look, controls[i], wanted), i))[:limit]
        controls = [controls[i] for i in sorted(ranked)]
    return controls


def labels(look: Look, about: str = "", limit: int = 90) -> dict[str, dict]:
    out: dict[str, dict] = {}
    taken: set[str] = set()
    order = {s.get("hwnd"): (s.get("kind") == "main", i) for i, s in enumerate(look.surfaces)}
    for node in sorted(worth_showing(look, about, limit), key=lambda n: order.get(n.get("surface"), (True, 0))):
        name, role = shown_name(node, look.window), str(node.get("role") or "")
        if name is None or (not name and not node.get("state") and role not in _TEXT_ROLES):
            continue
        label = f"{role_words(role)} {name}" if name.startswith("next to ") else name or role_words(role)
        label = " ".join(label.replace('"', "'").split())[:60].strip()
        for extra in ("", f" {role_words(role)}", *(f" {i}" for i in range(2, 40))):
            if f"{label}{extra}".lower() not in taken:
                label = f"{label}{extra}"
                break
        else:
            continue
        taken.add(label.lower())
        out[label] = node
    return out


def describe(look: Look, about: str = "", *, limit: int = 90, chars: int = 4200,
             named: Optional[Mapping[str, dict]] = None) -> str:
    controls = list(named.values()) if named is not None else worth_showing(look, about, limit)
    label_of_id = {str(node["id"]): label for label, node in (named or {}).items()}
    containers = [n for n in look.nodes if n.get("role") in _CONTAINERS and shown_name(n, look.window)]
    lines, used, left_out = [], 0, 0
    for surface in look.surfaces or [{"hwnd": None, "kind": "main"}]:
        kind = surface.get("kind")
        if kind != "main":
            label = ui_policy.scrub_text(str(surface.get("title") or ""), look.title)[:60]
            heading = f"{'Dialog' if kind == 'dialog' else 'Open menu or list'}{f' “{label}”' if label else ''}, in front:"
        else:
            heading = f"{look.app} window" + (" (blocked by the dialog above):" if surface.get("enabled") is False else ":")
        groups: dict[str, list[str]] = {}
        for node in controls:
            if surface.get("hwnd") is not None and node.get("surface") != surface.get("hwnd"):
                continue
            words = control_words(node, look.window)
            if words is None:
                continue
            around = [c for c in containers if c is not node and c.get("surface") == node.get("surface")
                      and _inside(node.get("rect"), c.get("rect"))]
            section = shown_name(min(around, key=lambda c: _area(c.get("rect"))), look.window) if around else ""
            entry = f"{node['id']} {words}"
            if named is not None:
                facts = re.search(r" \([^()]*\)$", words) if control_facts(node) else None
                entry = f'{role_words(str(node.get("role") or ""))} "{label_of_id[str(node["id"])]}"{facts.group(0) if facts else ""}'
            if used + len(entry) > chars:
                left_out += 1
                continue
            used += len(entry) + 2
            groups.setdefault(section or "", []).append(entry)
        if not groups:
            continue
        lines.append(heading)
        for section, entries in groups.items():
            lines.append(f"  {section}: " + "; ".join(entries) if section else "  " + "; ".join(entries))
    hidden = left_out + max(0, look.total - len(look.nodes))
    if hidden:
        lines.append(f"({hidden} more controls are not listed; use a control's name if you know it is there.)")
    if look.hidden_dialog:
        lines.append("(A dialog I may not touch is open.)")
    if look.busy:
        lines.append("(The app looks busy.)")
    if look.sparse and len(controls) < 4:
        lines.append("(This app shows few of its controls.)")
    if getattr(look, "ocr_lines", None):
        ocr_entries: list[str] = []
        for item in look.ocr_lines[:24]:
            txt = str(item.get("text") or "").strip().replace("\n", " ")[:60]
            if not txt:
                continue
            r = item.get("rect")
            if isinstance(r, (list, tuple)) and len(r) == 4:
                ocr_entries.append(f'"{txt}" @({int(r[0])},{int(r[1])},{int(r[2])},{int(r[3])})')
            else:
                ocr_entries.append(f'"{txt}"')
        if ocr_entries:
            lines.append("Visible text (OCR): " + "; ".join(ocr_entries))
    if getattr(look, "vlm_items", None):
        vlm_entries: list[str] = []
        for item in look.vlm_items[:16]:
            lbl = str(item.get("label") or "").strip().replace("\n", " ")[:60]
            if not lbl:
                continue
            r = item.get("bbox") or item.get("rect")
            if isinstance(r, (list, tuple)) and len(r) == 4:
                vlm_entries.append(f'"{lbl}" @({int(r[0])},{int(r[1])},{int(r[2])},{int(r[3])})')
            else:
                vlm_entries.append(f'"{lbl}"')
        if vlm_entries:
            lines.append("Visual icons (VLM): " + "; ".join(vlm_entries))
    return "\n".join(lines)


def augment_look_with_tier3(
    look: Any,
    image_bytes: bytes,
    *,
    width: int,
    height: int,
    query: str = "",
    grounder: Any = None,
    pack_enabled: Optional[bool] = None,
    cloud_escalate: Optional[bool] = None,
) -> list[dict[str, Any]]:
    """Populate `look.vlm_items` ONLY when UIA is sparse, OCR misses, and Tier 3 is opted in."""
    from nikki.agent import visual_grounding

    if not getattr(look, "sparse", False):
        return []
    ocr_lines = getattr(look, "ocr_lines", ()) or ()
    wanted = " ".join(str(query or "").split()).casefold()
    ocr_hit = bool(wanted) and any(wanted in str(item.get("text") or "").casefold() for item in ocr_lines)
    scene_stub = {
        "active_window": dict(getattr(look, "window", {}) or {}),
        "elements": list(getattr(look, "nodes", ()) or ()),
        "ocr_boxes": [
            {"text": item.get("text", ""), "rect": item.get("rect")}
            for item in ocr_lines
            if isinstance(item, Mapping) and item.get("rect")
        ],
    }
    screen = visual_grounding.build_screen_representation(scene_stub, min_uia_controls=4)
    hits = visual_grounding.run_tier3_grounding(
        image_bytes,
        width=width,
        height=height,
        query=query,
        screen=screen,
        ocr_matched=ocr_hit,
        grounder=grounder,
        pack_enabled=pack_enabled,
        cloud_escalate=cloud_escalate,
    )
    if hits:
        look.vlm_items = list(hits)
    return hits


def purpose_of(tool: str, args: Mapping[str, Any]) -> str:
    if tool == "app_click":
        desired = str(args.get("desired_state") or "")
        if desired:
            return {"on": "toggle", "off": "toggle", "select": "select", "expand": "expand", "collapse": "collapse"}[
                DESIRED_VERBS[desired]]
        return CLICK_WAYS.get(str(args.get("how") or "").strip().lower(), "click")
    return {"app_type": "type", "app_set": "set", "app_scroll": "scroll", "app_drag": "drag"}.get(tool, "")


def setting_for(node: Mapping[str, Any], value: str) -> tuple[str, dict[str, Any]]:
    role, actions = str(node.get("role") or ""), set(node.get("actions") or ())
    word = str(value).strip().lower()
    if role in ("edit", "doc"):
        return "type", {"text": str(value), "mode": "replace"}
    if (word in _ON_WORDS or word in _OFF_WORDS) and (role in ("chk", "btn", "menu", "ctrl", "item") or "tog" in actions):
        return ("on" if word in _ON_WORDS else "off"), {}
    if role in ("rad", "tab") or (role == "item" and "sel" in actions):
        return "select", {}
    if role == "combo":
        return "choose", {"text": str(value)}
    if role in ("slider", "spin"):
        found = _NUMBER_RE.search(str(value))
        return "set", {"text": found.group(0) if found else str(value)}
    return "set", {"text": str(value)}


def plan_act(tool: str, args: Mapping[str, Any], target: Mapping[str, Any]) -> tuple[str, dict[str, Any]]:
    if tool == "app_click":
        desired = str(args.get("desired_state") or "")
        if desired:
            return DESIRED_VERBS[desired], {}
        return CLICK_WAYS.get(str(args.get("how") or "").strip().lower(), "click"), {}
    if tool == "app_type":
        options: dict[str, Any] = {"text": str(args.get("text") or ""), "mode": "replace" if args.get("replace") else "append"}
        if args.get("submit"):
            options["submit"] = True
        return "type", options
    if tool == "app_set":
        return setting_for(target, str(args.get("value") if args.get("value") is not None else ""))
    if tool == "app_scroll":
        way, steps = scroll_way(args)
        return "scroll", {"direction": way, "steps": steps}
    if tool == "app_drag":
        return "drag", {"to": list(target.get("drop_at") or ())}
    return "click", {}


def scroll_way(args: Mapping[str, Any]) -> tuple[str, int]:
    way = str(args.get("direction") or "").strip().lower()
    try:
        amount = float(args.get("delta") or 0)
    except (TypeError, ValueError):
        amount = 0.0
    if way not in ("up", "down", "left", "right"):
        way = "up" if amount > 0 else "down"
    notches = abs(amount) / 120 if abs(amount) >= 40 else abs(amount)
    steps = args.get("steps") if type(args.get("steps")) is int else round(notches)
    return way, max(1, min(20, int(steps or 3)))


def element_for(node: Mapping[str, Any], window: Mapping[str, Any], surface: Mapping[str, Any]) -> dict[str, Any]:
    state = str(node.get("state") or "")
    return {
        "tag": "desktop_control",
        "type": str(node.get("role") or ""),
        "role": str(node.get("role") or ""),
        "name": str(node.get("name") or ""),
        "near": str(node.get("near") or ""),
        "hwnd": window.get("hwnd"),
        "pid": window.get("pid"),
        "title": str(window.get("title") or ""),
        "process": stem(window),
        "surface_title": str(surface.get("title") or ""),
        "surface_kind": str(surface.get("kind") or "main"),
        "element_id": str(node.get("id") or ""),
        "automation_id": str(node.get("automation_id") or ""),
        "rect": list(node.get("rect") or ()),
        "runtime_id": list(node.get("runtime_id") or ()),
        "actions": list(node.get("actions") or ()),
        "state": state,
        "states": [state] if state else [],
        "is_protected": bool(node.get("is_protected")),
        "is_enabled": node.get("is_enabled") is not False,
        "has_value": bool(node.get("has_value")),
    }


def label_of(target: Mapping[str, Any]) -> str:
    if target.get("is_protected"):
        return "a private box"
    name = " ".join(str(target.get("name") or "").split())[:60]
    if name:
        return f"'{name}'"
    near = " ".join(str(target.get("near") or "").split())[:60]
    return f"the {role_words(str(target.get('role') or ''))} next to '{near}'" if near else (
        f"the {role_words(str(target.get('role') or ''))}")


def spoken(verb: str, target: Mapping[str, Any], options: Mapping[str, Any]) -> str:
    label = label_of(target)
    if verb == "scroll":
        return f"Scrolled {options.get('direction') or 'down'}"
    if verb == "choose":
        return f"Set {label} to '{str(options.get('text') or '')[:60]}'"
    if verb == "set":
        return f"Set {label} to {str(options.get('text') or '')[:60]}"
    return f"{_DID.get(verb, 'Used')} {label}"


def outcome_of(result: Mapping[str, Any], verb: str, target: Mapping[str, Any], options: Mapping[str, Any],
               args: Mapping[str, Any]) -> ToolOutcome:
    effect, state = str(result.get("effect") or "none"), str(result.get("state") or "")
    did = spoken(verb, target, options)
    verified, already = result.get("verified") is True, result.get("already") is True
    data: dict[str, Any] = {
        "window": app_name(target), "control": label_of(target).strip("'"), "effect": effect, "verified": verified,
        "method": str(result.get("method") or ""), "state": state, "front": dict(result.get("front") or {}),
        "hwnd": target.get("hwnd"), "pid": target.get("pid"),
    }
    if already:
        data["changed"] = False
        evidence = {
            "text": f"{label_of(target)} already has that text.",
            "end": f"That's as far {options.get('direction') or 'down'} as it goes.",
        }.get(effect, f"{label_of(target)} was already set that way.")
        evidence = evidence[:1].upper() + evidence[1:]
    else:
        data.update(sent=result.get("sent") is not False, delivered=result.get("delivered") is not False,
                    changed=verified and effect not in ("none", "pointer", "focused"))
        tail = {
            "opened": " and something opened", "closed": " and it closed", "switched": " and the window changed",
            "end": ", and that's the end",
        }.get(effect, "")
        evidence = f"{did}{tail}." if verified else f"{did}, but I couldn't see that it did anything."
        if not verified and result.get("unsure"):
            evidence = f"{did}, but I couldn't confirm it."
    desired = str(args.get("desired_state") or "")
    if desired:
        data.update(desired_state=desired, state=desired if verified else (state or "unknown"),
                    before=desired if already else str(target.get("state") or ""))
    data["evidence"] = evidence
    return ToolOutcome(True, evidence, data)


def problem_words(code: str, message: str = "", target: Optional[Mapping[str, Any]] = None) -> str:
    label = label_of(target) if target else ""
    if label and code == "control_disabled":
        return f"{label[:1].upper()}{label[1:]} is greyed out right now."
    if label and code == "control_covered":
        return f"Something is covering {label}, so I couldn't press it."
    if code in _PROBLEMS:
        return _PROBLEMS[code]
    return str(message or "").strip() or "That didn't work."


def sentence(text: str) -> str:
    lines = [ln.strip() for ln in str(text or "").splitlines() if ln.strip()]
    return lines[0][:200] if lines else "that didn't work"


def names_of(nodes: Iterable[Mapping[str, Any]], window: Mapping[str, Any], limit: int = 6) -> str:
    seen: list[str] = []
    for node in nodes:
        words = control_words(node, window)
        if words and words not in seen:
            seen.append(words)
        if len(seen) >= limit:
            break
    return ", ".join(seen)

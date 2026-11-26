"""Give each 3D model smooth, human-looking transitions between its actions.

The balsam-generated model QML (Michelle.qml, Clonex.qml, ...) switches
clips by enabling one Timeline at a time, so a new action snaps the whole
skeleton into its first frame. This writes a <Model>Blend.qml beside each one
(the original stays the untouched source) where every action timeline is a
QtQuick.Timeline.BlendTrees node instead, mixed by one BlendAnimationNode:
on a new currentAction the outgoing clip keeps playing while the incoming one
fades in over FADE_MS, like a person shifting their weight into the next move.

Same `currentAction` property and same action names as the source model, so
the desktop scenes and AvatarDriver only change which file they load.
Timelines not tied to an action (Clonex's always-on blink, clips no action
uses) are left exactly as they were.

Run:  python scripts/blend_3d_models.py   (retarget_michelle_clips.py runs it for Michelle)
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ASSETS = Path(__file__).resolve().parent.parent / "nikki" / "assets" / "3d"
MODELS = {  # source model -> (the action it rests in, the head joint's id)
    ASSETS / "michelle" / "Michelle.qml": ("idle", "mixamorig_Head"),
    ASSETS / "clonex" / "Clonex.qml": ("idle", "head"),
    ASSETS / "mira" / "Mira.qml": ("Idle", "head"),
    ASSETS / "robot" / "RobotExpressive.qml": ("Idle", "head"),
}
# Body posture on top of every clip (E1 of docs/NIKKI_EMBODIMENT_PLAN.md):
# model file -> {part: joint id}. Driven by postureSpine (chest up +, curled
# -), postureShoulders (raised +, dropped -) and postureArmsIn (arms drawn
# toward the body +), all in degrees; nikki/avatar/posture.py sets them from
# her feeling. Mixamo rigs only for now.
POSTURE: dict[str, dict[str, str]] = {
    "Michelle.qml": {
        "spine": "mixamorig_Spine1",
        "l_shoulder": "mixamorig_LeftShoulder", "r_shoulder": "mixamorig_RightShoulder",
        "l_arm": "mixamorig_LeftArm", "r_arm": "mixamorig_RightArm",
        "l_forearm": "mixamorig_LeftForeArm", "r_forearm": "mixamorig_RightForeArm",
    },
}
# Per part, the rotations it combines: (axis, angle expression in degrees).
# Axes are in model space *at rest* (her T-pose): she faces +Z, her left is
# +X. A pivot sits in its parent bone's frame, so the axis turns with that
# bone -- for the spine, shoulders and upper arms the parent barely moves
# (model axes), but a forearm's pivot rides the animated upper arm, so its
# axis is the anatomical elbow axis: model Y in the T-pose, which becomes
# "lift the forearm forward" however the arm hangs.
#   spine     pitch about -X lifts the chest (like the head's lookPitch)
#   shoulders about +Z raises the left side, lowers the right: mirrored
#   arms      about +Z draws in / opens; about -X swings forward. They also
#             turn back by the spine's pitch: they hang under gravity, so a
#             curled chest mustn't swing her hands behind her.
#   forearms  about Y: the elbow bends forward (left -, right +)
# Talking gestures (nikki/avatar/talk_gestures.py) add to the same pivots.
_POSTURE_AXES = {
    "spine": [((-1.0, 0.0, 0.0), "postureSpine")],
    "l_shoulder": [((0.0, 0.0, 1.0), "(postureShoulders + gestureShrug)")],
    "r_shoulder": [((0.0, 0.0, 1.0), "-(postureShoulders + gestureShrug)")],
    "l_arm": [((0.0, 0.0, 1.0), "-(postureArmsIn - gestureOpen + gestureInL)"),
              ((-1.0, 0.0, 0.0), "(gestureFwdL - postureSpine)")],
    "r_arm": [((0.0, 0.0, 1.0), "(postureArmsIn - gestureOpen + gestureInR)"),
              ((-1.0, 0.0, 0.0), "(gestureFwdR - postureSpine)")],
    "l_forearm": [((0.0, 1.0, 0.0), "-gestureLiftL")],
    "r_forearm": [((0.0, 1.0, 0.0), "gestureLiftR")],
}
_GESTURE_PROPS = ("gestureFwdL", "gestureFwdR", "gestureLiftL", "gestureLiftR",
                  "gestureInL", "gestureInR", "gestureOpen", "gestureShrug")
FADE_MS = 300
# Sitting down and getting up are whole-body moves: a 300 ms crossfade made
# her drop to the ground. Fades into or out of these actions take longer.
SEATED_ACTIONS = frozenset({"sit", "sit_sleep", "sitting", "SitIdle", "Sitting", "BenchSitIdle"})
SEATED_FADE_MS = 900

# How a clip ends, where the source model has it wrong. The balsam export
# loops everything, so the robot sat down (and stood up) every 0.4 s and
# waved forever; the anime Nikki's SitDown ended by going back to Idle --
# standing her straight back up before sitting again. HOLD plays once and
# stays on the last frame (seated, fallen); a name plays once, then that.
HOLD = "hold"
ENDINGS: dict[str, dict[str, str]] = {
    "RobotExpressive.qml": {
        "Sitting": HOLD, "Death": HOLD, "Standing": "Idle",
        "Jump": "Idle", "Yes": "Idle", "No": "Idle", "Wave": "Idle",
        "Punch": "Idle", "ThumbsUp": "Idle", "WalkJump": "Idle",
    },
    "Mira.qml": {"SitDown": "SitIdle", "BenchSitDown": "BenchSitIdle"},
    "Clonex.qml": {"jump": "idle", "turn": "idle"},
}

# Nodes that must stay joined to a limb however clips are mixed: model file ->
# [(node id, the node it follows, that node's parent id)]. The robot's feet are
# IK targets hanging off the root bone, not children of its legs: each clip
# bakes the foot's position and the leg's rotations separately, which agree
# while one clip plays, but a crossfade averages them independently, so every
# turn or walk/run change pulled the feet loose from the legs (they floated
# beside them mid-fade). Here the foot's own position track is dropped and the
# foot rides the end of its lower leg instead -- it keeps its rotation track,
# so it still lies flat on the ground.
FOLLOW = {
    "RobotExpressive.qml": [
        ("foot_L", "lowerLeg_L_end", "bone"),
        ("foot_R", "lowerLeg_R_end", "bone"),
    ],
}

_TIMELINE = re.compile(r"^    Timeline \{\n.*?^    \}\n", re.M | re.S)
_QUAT = re.compile(r"rotation: Qt\.quaternion\(([^)]*)\)")
_VEC = re.compile(r"position: Qt\.vector3d\(([^)]*)\)")


def blended_path(source: Path) -> Path:
    return source.with_name(source.stem + "Blend.qml")


# -- quaternions (w, x, y, z) -----------------------------------------------------

def _qmul(a, b):
    aw, ax, ay, az = a
    bw, bx, by, bz = b
    return (aw * bw - ax * bx - ay * by - az * bz, aw * bx + ax * bw + ay * bz - az * by,
            aw * by - ax * bz + ay * bw + az * bx, aw * bz + ax * by - ay * bx + az * bw)


def _rotate(q, v):
    """v rotated by unit quaternion q."""
    w, x, y, z = _qmul(_qmul(q, (0.0, *v)), (q[0], -q[1], -q[2], -q[3]))
    return (x, y, z)


def _wrap_head(text: str, head_id: str) -> tuple[str, dict[str, tuple[float, float, float]]]:
    """The head's look pivot (see _wrap_pivot)."""
    return _wrap_pivot(text, head_id, "node._lookRotation", "look pivot at the head joint")


def _wrap_pivot(text: str, head_id: str, rotation: str, label: str) -> tuple[str, dict[str, tuple[float, float, float]]]:
    """Puts a pivot around a joint (first used for the head's look), so it can turn toward
    something on top of whatever clip is playing (the clips keep driving the
    head itself). Returns the new text and the model-space look axes
    (up / right / forward) expressed in the pivot's own frame -- every rig
    orients its bones differently, so "turn toward screen-right" has to be
    worked out per model.

    Two nested nodes: the outer sits at the head joint and rotates, the inner
    undoes that offset, so the head turns about its own joint (and the
    clips' animated head position still lands where it always did)."""
    start = re.search(rf"^( *)Node \{{\n\s*id: {head_id}\n", text, re.M)
    if start is None:
        raise ValueError(f"no head joint {head_id!r}")
    indent = start.group(1)
    # Walk the hierarchy above the head: its ancestors' rest rotations give
    # the frame the pivot lives in.
    stack: list[dict] = []
    for line in text[:start.start()].splitlines():
        s = line.strip()
        opens, closes = s.count("{"), s.count("}")
        for _ in range(closes - opens if closes > opens else 0):
            stack.pop()
        if opens > closes:
            stack.append({"rot": (1.0, 0.0, 0.0, 0.0)})
        elif stack and (m := _QUAT.match(s)):
            stack[-1]["rot"] = tuple(float(v) for v in m.group(1).split(","))
    frame = (1.0, 0.0, 0.0, 0.0)
    for entry in stack[1:]:  # stack[0] is the model root, whose frame *is* model space
        frame = _qmul(frame, entry["rot"])
    inverse = (frame[0], -frame[1], -frame[2], -frame[3])
    axes = {name: _rotate(inverse, v) for name, v in (("up", (0, 1, 0)), ("right", (1, 0, 0)), ("forward", (0, 0, 1)))}

    # The head block: from its "Node {" to the matching close.
    depth, i = 0, text.index("{", start.start())
    while True:
        if text[i] == "{":
            depth += 1
        elif text[i] == "}":
            depth -= 1
            if depth == 0:
                break
        i += 1
    end = text.index("\n", i) + 1
    head = text[start.start():end]
    own = head[head.index("\n") + 1:]  # the head's own properties: up to its first child node
    child = own.find("Node {")
    pos = _VEC.search(own if child < 0 else own[:child])
    p = tuple(float(v) for v in pos.group(1).split(",")) if pos else (0.0, 0.0, 0.0)
    neg = ", ".join(f"{-v:g}" for v in p)
    inner = "".join(f"        {line}" if line.strip() else line for line in head.splitlines(keepends=True))
    wrapped = (f"{indent}Node {{  // {label} (scripts/blend_3d_models.py)\n"
               f"{indent}    position: Qt.vector3d({', '.join(f'{v:g}' for v in p)})\n"
               f"{indent}    rotation: {rotation}\n"
               f"{indent}    Node {{\n"
               f"{indent}        position: Qt.vector3d({neg})\n"
               f"{inner}"
               f"{indent}    }}\n"
               f"{indent}}}\n")
    return text[:start.start()] + wrapped + text[end:], axes


def _attach_followers(text: str, model_file: str) -> str:
    """Apply FOLLOW: remove each follower's position keyframes and bind its
    position to the node it follows (see FOLLOW)."""
    for node_id, leader, parent in FOLLOW.get(model_file, []):
        group = re.compile(
            r"^        KeyframeGroup \{\n            target: %s\n            property: \"position\"\n"
            r"            keyframeSource: [^\n]+\n        \}\n" % re.escape(node_id), re.M)
        text = group.sub("", text)
        node = re.compile(r"(id: %s\n\s+objectName: \"[^\"]+\"\n(\s+))position: [^\n]+\n" % re.escape(node_id))
        found = node.search(text)
        if found is None:
            raise ValueError(f"{model_file}: no position line for {node_id}")
        text = node.sub(
            lambda m: f"{m.group(1)}position: {parent}.mapPositionFromScene({leader}.scenePosition)\n", text, count=1)
    return text


def convert(source: Path, rest_action: str | None = None, head_id: str | None = None) -> Path:
    default_rest, default_head = MODELS.get(source.resolve(), ("idle", None))
    rest_action, head_id = rest_action or default_rest, head_id or default_head
    text = source.read_text(encoding="utf-8")
    clips: dict[str, str] = {}  # action -> blend node id
    rest_node = None

    def rewrite(match: re.Match) -> str:
        nonlocal rest_node
        block = match.group(0)
        enabled = re.search(r"^        enabled: (.+)$", block, re.M)
        actions = re.findall(r'currentAction === "(\w+)"', enabled.group(1)) if enabled else []
        if not actions:
            return block  # blink, or a clip no action plays: untouched
        timeline_id = re.search(r"^        id: (\w+)$", block, re.M).group(1)
        node_id = f"clip_{timeline_id}"
        for action in actions:
            clips.setdefault(action, node_id)
        is_rest = rest_action in actions
        if is_rest:
            rest_node = node_id
        block = block.replace(enabled.group(0), "        enabled: false  // sampled by the blend tree below instead")
        # The animation moves out of the timeline's own list: a
        # TimelineAnimationNode only advances an animation it owns.
        anim = re.search(r"^        animations: TimelineAnimation \{\n(.*?)^        \}\n", block, re.M | re.S)
        block = block.replace(anim.group(0), "")
        body = "".join(line[4:] if line.startswith("    ") else line for line in anim.group(1).splitlines(keepends=True))
        # The mixer starts and stops the animations itself (see _play below).
        body = re.sub(r"^(\s*)running: .+$", rf"\1running: {'true' if is_rest else 'false'}", body, count=1, flags=re.M)
        # Her mood sets the pace (node.tempo: >1 livelier, <1 slower).
        body = re.sub(r"^(\s*)duration: (\d+)", r"\1duration: \2 / node.tempo", body, count=1, flags=re.M)
        if "sim_balance" in actions:
            body = re.sub(r"^(\s*)duration: .+$", r"\1duration: 2800 / node.tempo", body, count=1, flags=re.M)
            body = re.sub(r"^(\s*)to: .+$", r"\1to: 2800", body, count=1, flags=re.M)
        ending = next((ENDINGS[source.name][a] for a in actions if a in ENDINGS.get(source.name, {})), None)
        if ending is not None:
            # Play once instead of looping, then hold or move on (ENDINGS).
            body = re.sub(r"^(\s*)loops: .+$", r"\1loops: 1", body, count=1, flags=re.M)
            body = re.sub(r"^\s*onFinished: \{.*?^        \}\n|^\s*onFinished: .+\n", "", body, count=1, flags=re.M | re.S)
            if ending != HOLD:
                body += f"        onFinished: if (node._to === {node_id}) node.currentAction = \"{ending}\"\n"
        return (block
                + f"    TimelineAnimation {{\n        id: {timeline_id}_anim\n{body}    }}\n"
                + f"    TimelineAnimationNode {{ id: {node_id}; timeline: {timeline_id}; animation: {timeline_id}_anim }}\n")

    text = _TIMELINE.sub(rewrite, text)
    text = _attach_followers(text, source.name)
    if rest_node is None:
        raise ValueError(f"{source.name}: no timeline plays the rest action {rest_action!r}")
    text, axes = _wrap_head(text, head_id)

    def vec(v):
        return "Qt.vector3d(" + ", ".join(f"{c:.5f}" for c in v) + ")"

    posture_qml = ""
    joints = POSTURE.get(source.name, {})
    if joints:
        lines = [
            "    // -- Posture: her feeling in her whole body, on top of whatever clip plays (generated) --",
            "    property real postureSpine: 0      // degrees: chest up +, curled -",
            "    property real postureShoulders: 0  // degrees: raised +, dropped -",
            "    property real postureArmsIn: 0     // degrees: arms drawn toward the body +",
            "    Behavior on postureSpine { SmoothedAnimation { velocity: 12 } }",
            "    Behavior on postureShoulders { SmoothedAnimation { velocity: 12 } }",
            "    Behavior on postureArmsIn { SmoothedAnimation { velocity: 15 } }",
            "    // talking gestures (nikki/avatar/talk_gestures.py), degrees; fast easing smooths the tick",
            *[f"    property real {p}: 0" for p in _GESTURE_PROPS],
            *[f"    Behavior on {p} {{ SmoothedAnimation {{ velocity: 260 }} }}" for p in _GESTURE_PROPS],
        ]
        for part, joint in joints.items():
            text, frame = _wrap_pivot(text, joint, f"node._posture_{part}", f"posture pivot ({part})")
            terms = []
            for model_axis, angle in _POSTURE_AXES[part]:
                # the model-space axis, expressed in this pivot's own frame
                axis = tuple(model_axis[0] * r + model_axis[1] * u + model_axis[2] * f
                             for r, u, f in zip(frame["right"], frame["up"], frame["forward"]))
                terms.append(f"Quaternion.fromAxisAndAngle({vec(axis)}, {angle})")
            lines.append(f"    readonly property quaternion _posture_{part}: " + " .times(".join(terms) + ")" * (len(terms) - 1))
        posture_qml = "\n".join(lines) + "\n"

    up, right, forward = axes["up"], axes["right"], axes["forward"]
    down = tuple(-c for c in right)  # +pitch looks up: about model-space -X
    text = text.replace("import QtQuick.Timeline\n", "import QtQuick.Timeline\nimport QtQuick.Timeline.BlendTrees\n", 1)
    table = ",\n".join(f'        "{a}": {n}' for a, n in sorted(clips.items()))
    seated = ", ".join(sorted({n for a, n in clips.items() if a in SEATED_ACTIONS and n != rest_node}))
    controller = f"""
    // -- Head look and pace, on top of whatever clip plays (generated) --
    property real lookYaw: 0    // degrees, + toward screen-right
    property real lookPitch: 0  // degrees, + up
    property real lookRoll: 0   // degrees, + tilts toward screen-right
    property real tempo: 1.0    // clip speed: her mood's pace
    readonly property quaternion _lookRotation: Quaternion.fromAxesAndAngles(
        {vec(up)}, lookYaw, {vec(down)}, lookPitch, {vec(forward)}, -lookRoll)
{posture_qml}
    // -- Crossfade between actions (generated by scripts/blend_3d_models.py) --
    readonly property var _clips: ({{
{table}
    }})
    readonly property var _seatedClips: [{seated}]
    property var _from: null
    property var _to: {rest_node}
    property real _mix: 1.0

    BlendAnimationNode {{
        source1: node._from ? node._from : node._to
        source2: node._to
        weight: node._mix
        outputEnabled: true
    }}
    NumberAnimation {{
        id: _fade
        target: node
        property: "_mix"
        from: 0
        to: 1
        duration: {FADE_MS}
        easing.type: Easing.InOutQuad
        onFinished: {{
            if (node._from && node._from !== node._to)
                node._from.animation.stop();
            node._from = null;
        }}
    }}
    onCurrentActionChanged: _play(currentAction)

    function _play(action) {{
        var next = _clips[action] || _clips["{rest_action}"];
        if (next === _to)
            return;
        if (_from && _from !== next)
            _from.animation.stop();  // a third action mid-fade: drop the oldest
        _from = _to;
        _to = next;
        if (!next.animation.running)
            next.animation.restart();
        _fade.duration = (_seatedClips.indexOf(_from) >= 0 || _seatedClips.indexOf(next) >= 0) ? {SEATED_FADE_MS} : {FADE_MS};
        _mix = 0;
        _fade.restart();
    }}
}}
"""
    body = text.rstrip()
    if not body.endswith("}"):
        raise ValueError(f"{source.name}: unexpected end of file")
    out = blended_path(source)
    out.write_text(body[:-1].rstrip() + "\n" + controller, encoding="utf-8")
    print(f"{out.name}: {len(set(clips.values()))} clips, {len(clips)} actions, rests in {rest_action!r}")
    return out


def main(argv: list[str]) -> int:
    targets = [Path(a).resolve() for a in argv] or list(MODELS)
    for source in targets:
        convert(source)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

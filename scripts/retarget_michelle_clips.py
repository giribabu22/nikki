"""Retarget the Xbot Mixamo clips (idle, walk, run, ...) onto the Michelle skeleton.

Both rigs are Mixamo, but their bones are oriented differently (Xbot's locals are
identity and world-aligned, Michelle's point down each bone, and her armature is
rotated +90 deg on X), so copying local rotations across twists her limbs. This
re-expresses each Xbot frame as a world-space rotation delta from the Xbot rest
pose, applies that delta to Michelle's rest pose, and converts back to Michelle's
local space. The hips translation is moved into Michelle's frame and scaled by
the hip-height ratio.

Reads   nikki/assets/3d/xbot/animations/*_<index>.qad
Writes  nikki/assets/3d/michelle/animations/mixamorig_<Bone>_{rotation,position}_<clip>.qad

Run:  python scripts/retarget_michelle_clips.py [--check]
"""
from __future__ import annotations

import argparse
import json
import re
import struct
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import blend_3d_models  # noqa: E402  (sibling script)

ASSETS = Path(__file__).resolve().parent.parent / "nikki" / "assets" / "3d"
XBOT_QML = ASSETS / "xbot" / "Xbot.qml"
MICHELLE_QML = ASSETS / "michelle" / "Michelle.qml"
XBOT_ANIM = ASSETS / "xbot" / "animations"
MICHELLE_ANIM = ASSETS / "michelle" / "animations"

# Michelle clip name -> Xbot timeline objectName
CLIPS = {
    "agree": "agree",
    "headShake": "headShake",
    "idle": "idle",
    "run": "run",
    "sad": "sad_pose",
    "sneak": "sneak_pose",
    "walk": "walk",
}

# Michelle.qml timelines: (clip file suffix, [(anim id, actions, mode, from, to)]).
# mode: "loop" repeats, "once" plays then hands back to "idle", "hold" plays and
# stays on the last frame. The samba ("dance") is Michelle's own clip; wave and
# cheer play the parts of it where her arms go up.
TIMELINES = [
    ("idle", [("idle", ["idle", "stand", "listen"], "loop", None, None)]),
    ("walk", [("walk", ["walk"], "loop", None, None)]),
    ("run", [("run", ["run"], "loop", None, None)]),
    ("sad", [("pose", ["pose", "sad_pose"], "hold", None, None)]),
    # Built from her own skeleton by scripts/make_michelle_sit.py (no source clip).
    ("sit", [("sit", ["sit", "SitIdle", "sitting"], "loop", None, None)]),
    ("sitSleep", [("sit_sleep", ["sit_sleep"], "loop", None, None)]),
    ("perch", [("perch", ["perch"], "loop", None, None)]),
    # Built from her own skeleton by scripts/make_michelle_moves.py (E3 of
    # docs/NIKKI_EMBODIMENT_PLAN.md): actions that used to borrow a clip.
    ("bow", [("bow", ["bow"], "once", None, None)]),
    ("thankYou", [("thank_you", ["thank_you"], "once", None, None)]),
    ("stretch", [("stretch", ["stretch"], "once", None, None)]),
    ("shrug", [("shrug", ["shrug"], "once", None, None)]),
    ("proud", [("proud", ["proud"], "hold", None, None)]),
    ("sulk", [("sulk", ["sulk"], "hold", None, None)]),
    ("tiltHead", [("tilt_head", ["tilt_head", "tease"], "once", None, None)]),
    ("celebrate", [("celebrate", ["celebrate"], "once", None, None)]),
    ("thoughtful", [("thoughtful", ["thoughtful"], "hold", None, None)]),
    ("talk", [("talk", ["talk"], "once", None, None)]),
    ("apology", [("apology", ["apology"], "once", None, None)]),
    ("jump", [("jump", ["jump", "bounce"], "once", None, None)]),
    ("walkStart", [("walk_start", ["walk_start"], "once", None, None)]),
    ("walkStop", [("walk_stop", ["walk_stop"], "once", None, None)]),
    ("agree", [("happy", ["happy", "agree"], "once", None, None)]),
    ("headShake", [("shy", ["shy", "headShake"], "once", None, None)]),
    ("sneak", [("surprise", ["surprise", "sneak_pose"], "once", None, None)]),
    ("dance", [
        ("dance", ["dance", "SambaDance"], "loop", None, None),
        ("wave", ["wave"], "once", 0, 2000),
        ("cheer", ["cheer", "Jump"], "once", 11000, 14000),
    ]),
]

# Clips imported from the physics sandbox (scripts/import_sim_clip.py) are
# listed here, so rewriting the timelines from any clip script keeps them.
SIM_CLIPS_FILE = MICHELLE_ANIM / "sim_clips.json"


def sim_timelines() -> list[tuple]:
    if not SIM_CLIPS_FILE.exists():
        return []
    return [(c["suffix"], [(c["action"], [c["action"]], "loop" if c["loop"] else "once", None, None)])
            for c in json.loads(SIM_CLIPS_FILE.read_text(encoding="utf-8"))]


TIMELINES += sim_timelines()

# The pose clips are 2 keys over 67 ms (neutral -> pose): ease into the pose
# over this long instead, so it reads as a move and stays on screen.
POSE_MS = 1500

QAD_MAGIC = b"\x72QTimelineKeyframes"
QAD_VEC3 = 0x1013
QAD_QUAT = 0x1015


# --- .qad (CBOR) keyframe files ------------------------------------------------

def read_qad(path: Path) -> tuple[int, list[tuple[float, int, list[float]]]]:
    data = path.read_bytes()
    if data[0] != 0x9F or data[1:20] != QAD_MAGIC or data[21] != 0x19 or data[24] != 0x9F:
        raise ValueError(f"not a timeline keyframe file: {path}")
    mtype = struct.unpack(">H", data[22:24])[0]
    width = 4 if mtype == QAD_QUAT else 3
    vals: list[float] = []
    i = 25
    while data[i] != 0xFF:
        tag = data[i]
        if tag == 0xFA:
            vals.append(struct.unpack(">f", data[i + 1:i + 5])[0])
            i += 5
        elif tag < 0x18:
            vals.append(tag)
            i += 1
        elif tag == 0x18:
            vals.append(data[i + 1])
            i += 2
        else:
            raise ValueError(f"{path}: unexpected CBOR byte {tag:#x}")
    step = 2 + width
    keys = [(vals[k], int(vals[k + 1]), vals[k + 2:k + step]) for k in range(0, len(vals), step)]
    return mtype, keys


def write_qad(path: Path, mtype: int, keys: list[tuple[float, list[float]]]) -> None:
    out = bytearray(b"\x9f" + QAD_MAGIC + b"\x01\x19" + struct.pack(">H", mtype) + b"\x9f")
    for frame, value in keys:
        out += b"\xfa" + struct.pack(">f", frame) + b"\x00"
        for v in value:
            out += b"\xfa" + struct.pack(">f", v)
    out += b"\xff\xff"
    path.write_bytes(bytes(out))


# --- quaternions (w, x, y, z) ---------------------------------------------------

def qmul(a, b):
    aw, ax, ay, az = a
    bw, bx, by, bz = b
    return np.array([
        aw * bw - ax * bx - ay * by - az * bz,
        aw * bx + ax * bw + ay * bz - az * by,
        aw * by - ax * bz + ay * bw + az * bx,
        aw * bz + ax * by - ay * bx + az * bw,
    ])


def qinv(q):
    return np.array([q[0], -q[1], -q[2], -q[3]]) / np.dot(q, q)


def qrot(q, v):
    return qmul(qmul(q, np.array([0.0, *v])), qinv(q))[1:]


def slerp(a, b, t):
    d = np.dot(a, b)
    if d < 0:
        b, d = -b, -d
    if d > 0.9995:
        r = a + t * (b - a)
        return r / np.linalg.norm(r)
    th = np.arccos(d)
    return (np.sin((1 - t) * th) * a + np.sin(t * th) * b) / np.sin(th)


# --- skeletons from the balsam-generated QML ------------------------------------

def parse_skeleton(qml: Path):
    """Return {bone: (parent_bone|None, position, rotation)} for mixamorig nodes."""
    bones: dict[str, tuple] = {}
    stack: list[dict] = []
    for line in qml.read_text(encoding="utf-8").splitlines():
        s = line.strip()
        if s.startswith("Timeline"):
            break
        if s.endswith("{"):
            parent = next((b["name"] for b in reversed(stack) if b.get("name")), None)
            stack.append({"parent": parent, "pos": [0.0, 0.0, 0.0], "rot": [1.0, 0.0, 0.0, 0.0]})
            continue
        if s == "}":
            blk = stack.pop()
            if blk.get("name"):
                bones[blk["name"]] = (blk["parent"], np.array(blk["pos"]), np.array(blk["rot"]))
            continue
        if not stack:
            continue
        if m := re.match(r'objectName: "mixamorig:(\w+)"', s):
            stack[-1]["name"] = m.group(1)
        elif m := re.match(r"position: Qt\.vector3d\(([^)]*)\)", s):
            stack[-1]["pos"] = [float(v) for v in m.group(1).split(",")]
        elif m := re.match(r"rotation: Qt\.quaternion\(([^)]*)\)", s):
            stack[-1]["rot"] = [float(v) for v in m.group(1).split(",")]
    return bones


def armature_rotation(qml: Path) -> np.ndarray:
    """Rotation of the node that holds mixamorig:Hips (Michelle: +90 X, Xbot: identity)."""
    text = qml.read_text(encoding="utf-8")
    head = text[:text.index('objectName: "mixamorig:Hips"')]
    blk = head[head.rindex("    Node {\n        id:"):]
    m = re.search(r"^        rotation: Qt\.quaternion\(([^)]*)\)", blk, re.M)
    return np.array([float(v) for v in m.group(1).split(",")]) if m else np.array([1.0, 0, 0, 0])


def topo(bones):
    order, seen = [], set()

    def visit(b):
        if b in seen:
            return
        p = bones[b][0]
        if p is not None:
            visit(p)
        seen.add(b)
        order.append(b)

    for b in bones:
        visit(b)
    return order


def globals_of(bones, order, root_rot, local_rot):
    g = {}
    for b in order:
        p = bones[b][0]
        g[b] = qmul(g[p] if p else root_rot, local_rot[b])
    return g


# --- Xbot clip sampling ---------------------------------------------------------

def xbot_clip_tracks(clip: str):
    """{(bone, 'rotation'|'position'): keys} for the Xbot timeline with objectName `clip`."""
    text = XBOT_QML.read_text(encoding="utf-8")
    start = text.index(f'objectName: "{clip}"')
    end = text.find("Timeline {", start)
    tracks = {}
    for m in re.finditer(r'target: mixamorig_(\w+)\s*property: "(\w+)"\s*keyframeSource: "animations/([^"]+)"',
                         text[start:end if end > 0 else None]):
        _, keys = read_qad(XBOT_ANIM / m.group(3))
        tracks[(m.group(1), m.group(2))] = [(f, np.array(v)) for f, _, v in keys]
    return tracks


def sample(keys, t, is_quat):
    if t <= keys[0][0]:
        return keys[0][1]
    for (f0, v0), (f1, v1) in zip(keys, keys[1:]):
        if f0 <= t <= f1:
            u = 0.0 if f1 == f0 else (t - f0) / (f1 - f0)
            return slerp(v0, v1, u) if is_quat else v0 + u * (v1 - v0)
    return keys[-1][1]


def check_rest_poses(xb, mb, xroot, mroot):
    """Compare world-space bone directions; the delta retarget assumes matching rest poses."""
    xo, mo = topo(xb), topo(mb)
    gx = globals_of(xb, xo, xroot, {b: xb[b][2] for b in xb})
    gm = globals_of(mb, mo, mroot, {b: mb[b][2] for b in mb})
    worst = []
    for b, (p, pos, _) in mb.items():
        if p is None or p not in xb or b not in xb:
            continue
        dm = qrot(gm[p], pos)
        dx = qrot(gx[p], xb[b][1])
        if np.linalg.norm(dm) < 1e-3 or np.linalg.norm(dx) < 1e-3:
            continue
        cos = np.dot(dm, dx) / np.linalg.norm(dm) / np.linalg.norm(dx)
        worst.append((float(np.degrees(np.arccos(np.clip(cos, -1, 1)))), f"{p}->{b}"))
    worst.sort(reverse=True)
    return worst


SAMBA_DRIFT_WINDOW_MS = 1500


def write_inplace_samba(rest_hips: np.ndarray) -> None:
    """The samba (clip "0", Michelle's own) travels her hips ~40 cm sideways
    and forward/back, which walks her out of the small desktop-pet window.
    "dance" is the same clip with that slow drift taken out: hips x/y minus
    their moving average, so the sway and bounce stay but she dances in place."""
    _, keys = read_qad(MICHELLE_ANIM / "mixamorig_Hips_position_0.qad")
    frames = np.array([k[0] for k in keys])
    pos = np.array([k[2] for k in keys])
    half = SAMBA_DRIFT_WINDOW_MS / 2
    out = []
    for f, p in zip(frames, pos):
        near = np.abs(frames - f) <= half
        drift = pos[near].mean(axis=0)
        out.append((float(f), [p[0] - drift[0] + rest_hips[0], p[1] - drift[1] + rest_hips[1], p[2]]))
    write_qad(MICHELLE_ANIM / "mixamorig_Hips_position_dance.qad", QAD_VEC3, out)


def clip_end(suffix: str) -> int:
    return round(max(k[0] for p in MICHELLE_ANIM.glob(f"mixamorig_*_{suffix}.qad") for k in read_qad(p)[1]))


def write_timelines(bone_ids: list[str]) -> None:
    """Replace everything after the first '// Animations:' marker in Michelle.qml."""
    text = MICHELLE_QML.read_text(encoding="utf-8")
    head = text[:text.index("    // Animations:")]
    # One Timeline per animation (wave and cheer get their own copy of the
    # samba's keyframes): scripts/blend_3d_models.py pairs each timeline
    # with exactly one animation to crossfade between them.
    out = [head + "    // Animations: one Timeline per action, picked by currentAction.\n"]
    for suffix, anims in TIMELINES:
        end = clip_end(suffix)
        for aid, actions, mode, lo, hi in anims:
            cond = " || ".join(f'node.currentAction === "{a}"' for a in actions)
            lo, hi = (0 if lo is None else lo), (end if hi is None else hi)
            is_pose = mode != "loop" and hi - lo < POSE_MS
            out.append(f"    Timeline {{\n"
                       f"        id: {aid}_timeline\n"
                       f"        objectName: \"{aid}\"\n"
                       f"        property real framesPerSecond: 1000\n"
                       f"        startFrame: 0\n"
                       f"        endFrame: {end}\n"
                       f"        currentFrame: 0\n"
                       f"        enabled: ({cond})\n"
                       f"        animations: TimelineAnimation {{\n"
                       f"            duration: {POSE_MS if is_pose else hi - lo}\n"
                       f"            from: {lo}\n"
                       f"            to: {hi}\n"
                       f"            running: ({cond})\n"
                       f"            loops: {'Animation.Infinite' if mode == 'loop' else 1}\n")
            if is_pose:
                out.append("            easing.type: Easing.OutCubic\n")
            if mode == "once":
                out.append(f"            onFinished: if ({cond}) node.currentAction = \"idle\"\n")
            out.append("        }\n")
            for path in sorted(MICHELLE_ANIM.glob(f"mixamorig_*_{suffix}.qad")):
                bone, prop = re.match(rf"mixamorig_(\w+)_(position|rotation)_{suffix}\.qad$", path.name).groups()
                if bone not in bone_ids:
                    continue
                out.append(f"        KeyframeGroup {{\n"
                           f"            target: mixamorig_{bone}\n"
                           f"            property: \"{prop}\"\n"
                           f"            keyframeSource: \"animations/{path.name}\"\n"
                           f"        }}\n")
            out.append("    }\n")
    MICHELLE_QML.write_text("".join(out) + "}\n", encoding="utf-8")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true", help="only report rest-pose agreement")
    args = ap.parse_args()

    xb, mb = parse_skeleton(XBOT_QML), parse_skeleton(MICHELLE_QML)
    xroot, mroot = armature_rotation(XBOT_QML), armature_rotation(MICHELLE_QML)
    worst = check_rest_poses(xb, mb, xroot, mroot)
    print(f"rest pose: {len(mb)} Michelle bones, {len(xb)} Xbot bones; worst direction gaps:")
    for ang, name in worst[:6]:
        print(f"  {ang:5.1f} deg  {name}")
    if args.check:
        return 0

    xo, mo = topo(xb), topo(mb)
    gx_rest = globals_of(xb, xo, xroot, {b: xb[b][2] for b in xb})
    gm_rest = globals_of(mb, mo, mroot, {b: mb[b][2] for b in mb})
    xhips_rest = xb["Hips"][1]
    mhips_world_rest = qrot(mroot, mb["Hips"][1])
    ratio = abs(mhips_world_rest[1]) / abs(qrot(xroot, xhips_rest)[1])
    shared = [b for b in mo if b in xb]

    for name, xclip in CLIPS.items():
        tracks = xbot_clip_tracks(xclip)
        times = sorted({float(f) for keys in tracks.values() for f, _ in keys})
        out_rot = {b: [] for b in shared}
        out_pos = []
        prev = {}
        for t in times:
            xl = {b: (sample(tracks[(b, "rotation")], t, True) if (b, "rotation") in tracks else xb[b][2]) for b in xb}
            gx = globals_of(xb, xo, xroot, xl)
            gm = {}
            for b in mo:
                p = mb[b][0]
                pg = gm[p] if p else mroot
                if b in xb:
                    gm[b] = qmul(qmul(gx[b], qinv(gx_rest[b])), gm_rest[b])
                    q = qmul(qinv(pg), gm[b])
                    q /= np.linalg.norm(q)
                    if b in prev and np.dot(prev[b], q) < 0:
                        q = -q
                    prev[b] = q
                    out_rot[b].append((t, q))
                else:
                    gm[b] = qmul(pg, mb[b][2])
            xp = sample(tracks[("Hips", "position")], t, False) if ("Hips", "position") in tracks else xhips_rest
            world = mhips_world_rest + ratio * (qrot(xroot, xp) - qrot(xroot, xhips_rest))
            out_pos.append((t, qrot(qinv(mroot), world)))

        for stale in MICHELLE_ANIM.glob(f"mixamorig_*_{name}.qad"):
            stale.unlink()
        for b, keys in out_rot.items():
            write_qad(MICHELLE_ANIM / f"mixamorig_{b}_rotation_{name}.qad", QAD_QUAT, [(t, list(q)) for t, q in keys])
        write_qad(MICHELLE_ANIM / f"mixamorig_Hips_position_{name}.qad", QAD_VEC3, [(t, list(p)) for t, p in out_pos])
        print(f"{name:10s} <- {xclip:11s} {len(times):4d} keys, {times[-1]:7.0f} ms, {len(out_rot) + 1} tracks")

    write_inplace_samba(mb["Hips"][1])
    print("dance      <- 0 (samba)   hips drift removed")
    write_timelines(list(mb))
    print(f"rewrote timelines in {MICHELLE_QML.name}")
    blend_3d_models.convert(MICHELLE_QML)
    return 0


if __name__ == "__main__":
    sys.exit(main())

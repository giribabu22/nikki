"""Give Michelle real seated clips: "sit" (on the ground, knees drawn up,
forearms resting on them, breathing), "sit_sleep" (arms folded over her
knees, head down on them) and "perch" (sitting on a ledge -- a window's top
edge -- with her legs hanging down and swinging slowly, hands beside her).

Michelle's rig came with no sitting animation, so every sit used to play her
"sad" standing pose. These clips are built from her own skeleton: start from
the first frame of her idle clip, aim each changed bone at a target direction
in world space (Y up, +Z the way she faces, +X her left), place the hips, and
convert back to the rig's local rotations. A slow breath (a few degrees
through the spine and arms) or leg swing keeps the pose from looking frozen.

Writes  nikki/assets/3d/michelle/animations/mixamorig_<Bone>_{rotation,position}_{sit,sitSleep,perch}.qad
then regenerates Michelle.qml's timelines and MichelleBlend.qml.

Run:  python scripts/make_michelle_sit.py
Check by eye:  python scripts/render_avatar.py michelle perch --out <dir>
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import blend_3d_models  # noqa: E402
import retarget_michelle_clips as R  # noqa: E402

BREATH_MS = 4200  # one slow breath: out, in, out


def _unit(v) -> np.ndarray:
    v = np.asarray(v, dtype=float)
    return v / np.linalg.norm(v)


def _rotation_between(a, b) -> np.ndarray:
    """Shortest-arc quaternion (w, x, y, z) taking direction a onto b."""
    a, b = _unit(a), _unit(b)
    d = float(np.dot(a, b))
    if d > 0.999999:
        return np.array([1.0, 0, 0, 0])
    if d < -0.999999:
        axis = np.cross(a, [1, 0, 0])
        if np.linalg.norm(axis) < 1e-6:
            axis = np.cross(a, [0, 1, 0])
        axis = _unit(axis)
        return np.array([0.0, *axis])
    q = np.array([1.0 + d, *np.cross(a, b)])
    return q / np.linalg.norm(q)


def _mirror(v) -> list[float]:
    return [-v[0], v[1], v[2]]


# Bone -> the direction (world) from this joint to its child joint.
_LEFT = {
    "LeftUpLeg": (0.22, 0.70, 0.68),  # knees drawn up, a little apart
    "LeftLeg": (-0.02, -0.72, 0.69),  # shins down to feet flat near her
    "LeftFoot": (0.02, -0.15, 0.99),  # feet flat on the ground
    "LeftArm": (0.18, -0.55, 0.82),  # arms forward...
    "LeftForeArm": (-0.10, 0.05, 0.99),  # ...forearms resting across her knees
}
_SLEEP_LEFT = {
    **_LEFT,
    "LeftArm": (0.10, -0.45, 0.89),  # arms folded over her knees, head down on them
    "LeftForeArm": (-0.55, 0.10, 0.83),
}


def _pose_targets(sleep: bool) -> dict[str, tuple]:
    left = _SLEEP_LEFT if sleep else _LEFT
    targets = dict(left)
    targets.update({k.replace("Left", "Right"): tuple(_mirror(v)) for k, v in left.items()})
    if sleep:
        targets.update({"Spine": (0, 0.90, 0.44), "Spine1": (0, 0.85, 0.53), "Neck": (0, 0.30, 0.95)})
    else:
        targets.update({"Spine": (0, 0.97, 0.24), "Spine1": (0, 0.98, 0.18), "Neck": (0, 0.98, 0.12)})
    return targets


_CHILD = {
    "Spine": "Spine1", "Spine1": "Spine2", "Neck": "Head",
    "LeftUpLeg": "LeftLeg", "LeftLeg": "LeftFoot", "LeftFoot": "LeftToeBase",
    "RightUpLeg": "RightLeg", "RightLeg": "RightFoot", "RightFoot": "RightToeBase",
    "LeftArm": "LeftForeArm", "LeftForeArm": "LeftHand",
    "RightArm": "RightForeArm", "RightForeArm": "RightHand",
}

SIT_HIPS_Y = 17.0  # world height of the hips node when seated on the ground
SIT_HIPS_Z = -8.0  # sits back a little, so her knees and feet stay in frame


def build_pose(bones, order, root, base_local, targets, breath: float):
    """Local rotations for every bone with `targets` applied in order."""
    local = dict(base_local)
    glob: dict[str, np.ndarray] = {}
    for b in order:
        parent = bones[b][0]
        pg = glob[parent] if parent else root
        g = R.qmul(pg, local[b])
        if b in targets and b in _CHILD and _CHILD[b] in bones:
            target = np.array(targets[b], dtype=float)
            if breath and b in ("Spine1", "Neck"):
                target = target + np.array([0, 0, -0.03 * breath])  # chest rises: a touch more upright
            if breath and b in ("LeftArm", "RightArm"):
                target = target + np.array([0, 0.02 * breath, 0])
            current = R.qrot(g, bones[_CHILD[b]][1])
            delta = _rotation_between(current, target)
            g = R.qmul(delta, g)
            q = R.qmul(R.qinv(pg), g)
            local[b] = q / np.linalg.norm(q)
        glob[b] = g
    return local


PERCH_HIPS_Y = 62.0  # world height of the hips when sitting on a ledge, feet hanging below
PERCH_HIPS_Z = -4.0
PERCH_SWING_MS = 4800  # one slow swing of the legs, forward and back


def _perch_targets(swing: float) -> dict[str, tuple]:
    """Sitting on an edge: thighs forward along it, shins hanging straight
    down (swinging `swing` forward on one leg, the same back on the other),
    hands resting on the ledge beside her."""
    return {
        "LeftUpLeg": (0.16, -0.02, 1.0), "RightUpLeg": (-0.16, -0.02, 1.0),
        "LeftLeg": (0.02, -1.0, 0.10 + swing), "RightLeg": (-0.02, -1.0, 0.10 - swing),
        "LeftFoot": (0.0, -0.45, 0.89), "RightFoot": (0.0, -0.45, 0.89),
        "LeftArm": (0.14, -0.94, 0.30), "RightArm": (-0.14, -0.94, 0.30),
        "LeftForeArm": (0.02, -0.55, 0.83), "RightForeArm": (-0.02, -0.55, 0.83),
        "Spine": (0, 0.98, 0.20), "Spine1": (0, 0.99, 0.14), "Neck": (0, 0.99, 0.12),
    }


def _clips():
    """(name, hips world position, [(time ms, targets, breath)]) for each clip."""
    sit_hips = (0.0, SIT_HIPS_Y, SIT_HIPS_Z)
    for name, sleep in (("sit", False), ("sitSleep", True)):
        targets = _pose_targets(sleep)
        yield name, sit_hips, [(0.0, targets, 0.0), (BREATH_MS / 2, targets, 1.0), (float(BREATH_MS), targets, 0.0)]
    swings = (-0.20, 0.0, 0.20, 0.0, -0.20)
    step = PERCH_SWING_MS / (len(swings) - 1)
    yield "perch", (0.0, PERCH_HIPS_Y, PERCH_HIPS_Z), [
        (i * step, _perch_targets(swing), 0.0) for i, swing in enumerate(swings)
    ]


def main() -> int:
    bones = R.parse_skeleton(R.MICHELLE_QML)
    root = R.armature_rotation(R.MICHELLE_QML)
    order = R.topo(bones)
    base = {b: bones[b][2] for b in bones}
    for b in bones:
        path = R.MICHELLE_ANIM / f"mixamorig_{b}_rotation_idle.qad"
        if path.exists():
            base[b] = np.array(R.read_qad(path)[1][0][2])

    for name, hips, frames in _clips():
        hips_local = R.qrot(R.qinv(root), np.array(hips, dtype=float))
        times = [t for t, _targets, _breath in frames]
        poses = [build_pose(bones, order, root, base, targets, breath) for _t, targets, breath in frames]
        for stale in R.MICHELLE_ANIM.glob(f"mixamorig_*_{name}.qad"):
            stale.unlink()
        prev: dict[str, np.ndarray] = {}
        for b in order:
            keys = []
            for t, pose in zip(times, poses):
                q = pose[b]
                if b in prev and np.dot(prev[b], q) < 0:
                    q = -q
                prev[b] = q
                keys.append((t, list(q)))
            R.write_qad(R.MICHELLE_ANIM / f"mixamorig_{b}_rotation_{name}.qad", R.QAD_QUAT, keys)
        R.write_qad(R.MICHELLE_ANIM / f"mixamorig_Hips_position_{name}.qad", R.QAD_VEC3,
                    [(t, list(hips_local)) for t in times])
        print(f"{name:9s} {len(order)} bones, {len(times)} keys over {times[-1]:.0f} ms")

    R.write_timelines(list(bones))
    blend_3d_models.convert(R.MICHELLE_QML)
    print(f"rewrote {R.MICHELLE_QML.name} timelines and its blend")
    return 0


if __name__ == "__main__":
    sys.exit(main())

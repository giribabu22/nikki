"""Give Michelle her own clips for actions that used to borrow another's
(E3 of docs/NIKKI_EMBODIMENT_PLAN.md): bow, thank you, stretch, shrug, a
proud hands-on-hips stance and a sulky arms-crossed one. Before this, bow
and thank_you played "happy", stretch and proud played "cheer", shrug
played "shy" and sulk/grumpy her head-down "pose".

Built from her own skeleton exactly like the sit clips
(make_michelle_sit.py): start from the first frame of her idle clip, aim
the upper-body bones at target directions in world space (Y up, +Z the way
she faces, +X her left) at each key, and keep her legs and hips as in idle.
Each move eases from neutral into its pose and, for one-shots, back out.

Writes  nikki/assets/3d/michelle/animations/mixamorig_<Bone>_{rotation,position}_<clip>.qad
then regenerates Michelle.qml's timelines and MichelleBlend.qml
(the clips are listed in retarget_michelle_clips.TIMELINES).

Run:   python scripts/make_michelle_moves.py
Check: python scripts/render_avatar.py michelle bow --out <dir>
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import blend_3d_models  # noqa: E402
import make_michelle_sit as S  # noqa: E402
import retarget_michelle_clips as R  # noqa: E402

# The shoulders (collarbones) can be aimed too: at their arm joint.
CHILD = {**S._CHILD, "LeftShoulder": "LeftArm", "RightShoulder": "RightArm"}

HANG_L = {"LeftArm": (0.10, -1.0, 0.04), "LeftForeArm": (0.05, -1.0, 0.10)}  # arms hanging at her sides


def _mirror(targets: dict[str, tuple]) -> dict[str, tuple]:
    """Left-side targets -> the same pose on her right side too."""
    out = dict(targets)
    for bone, v in targets.items():
        if bone.startswith("Left"):
            out["Right" + bone[4:]] = (-v[0], v[1], v[2])
    return out


BOW = _mirror({"Spine": (0, 0.85, 0.52), "Spine1": (0, 0.80, 0.60), "Neck": (0, 0.55, 0.83), **HANG_L})
THANKS = {
    **_mirror({"Spine": (0, 0.95, 0.30), "Spine1": (0, 0.94, 0.34), "Neck": (0, 0.78, 0.62), **HANG_L}),
    # right hand to her heart
    "RightArm": (-0.18, -0.86, 0.47), "RightForeArm": (0.78, 0.52, -0.05),
}
STRETCH = _mirror({
    "Spine": (0, 0.97, -0.22), "Spine1": (0, 0.96, -0.26), "Neck": (0, 0.88, -0.47),
    "LeftArm": (0.28, 0.96, -0.02), "LeftForeArm": (0.08, 1.0, 0.0),
})
SHRUG = _mirror({
    "LeftShoulder": (0.90, 0.40, 0.0),
    "LeftArm": (0.42, -0.86, 0.22), "LeftForeArm": (0.50, -0.05, 0.86),
    "Neck": (0.12, 0.98, 0.12),
})
PROUD = _mirror({
    "Spine": (0, 0.98, -0.16), "Spine1": (0, 0.98, -0.18), "Neck": (0, 0.99, -0.06),
    # elbows out, hands on her hips
    "LeftArm": (0.62, -0.74, -0.22), "LeftForeArm": (-0.72, -0.60, 0.34),
})
SULK = {
    **_mirror({"Spine": (0, 0.97, 0.22), "Neck": (0, 0.84, 0.54)}),
    # arms crossed: forearms across her front, the right one over the left
    "LeftArm": (0.22, -0.88, 0.42), "LeftForeArm": (-0.94, 0.16, 0.30),
    "RightArm": (-0.22, -0.86, 0.46), "RightForeArm": (0.93, 0.22, 0.30),
}
TILT_HEAD = {
    **_mirror({"Spine": (0, 0.99, 0.10), **HANG_L}),
    "Neck": (0.35, 0.92, 0.15),
}
CELEBRATE_1 = _mirror({
    "Spine": (0, 0.98, -0.15), "Spine1": (0, 0.97, -0.22), "Neck": (0, 0.92, -0.38),
    "LeftShoulder": (0.45, 0.82, 0.0),
    "LeftArm": (0.45, 0.85, 0.25), "LeftForeArm": (0.25, 0.92, 0.28),
})
CELEBRATE_2 = _mirror({
    "Spine": (0, 0.99, -0.10), "Spine1": (0, 0.98, -0.15), "Neck": (0, 0.95, -0.30),
    "LeftShoulder": (0.40, 0.85, 0.0),
    "LeftArm": (0.40, 0.88, 0.25), "LeftForeArm": (0.20, 0.95, 0.20),
})
THOUGHTFUL = {
    **_mirror({"Spine": (0, 0.98, 0.10), "Neck": (-0.12, 0.96, 0.25), **HANG_L}),
    "LeftArm": (0.15, -0.92, 0.35), "LeftForeArm": (-0.85, 0.15, 0.50),
    "RightArm": (-0.28, -0.68, 0.68), "RightForeArm": (0.35, 0.82, -0.45),
}
TALK_1 = _mirror({
    "Spine": (0, 0.98, 0.15), "Neck": (0, 0.98, 0.18),
    "LeftArm": (0.32, -0.78, 0.54), "LeftForeArm": (0.42, 0.35, 0.84),
})
TALK_2 = _mirror({
    "Spine": (0, 0.99, 0.12), "Neck": (0, 0.99, 0.12),
    "LeftArm": (0.38, -0.72, 0.58), "LeftForeArm": (0.48, 0.42, 0.77),
})
APOLOGY = _mirror({
    "Spine": (0, 0.90, 0.44), "Spine1": (0, 0.85, 0.52), "Neck": (0, 0.72, 0.69),
    "LeftArm": (0.22, -0.88, 0.42), "LeftForeArm": (-0.52, -0.38, 0.76),
})
# Jump: knees bend into a crouch, arms swing back for counter-momentum, then spring up.
# Three phases: crouch (0-200ms) -> apex (peak of jump, arms lifted) -> land crouch -> settle.
# The hips stay on the ground (we cannot physically lift her with keyframes); the visual
# "jump" comes from the exaggerated arm/spine motion the physics sim would produce.
JUMP_CROUCH = _mirror({
    "Spine": (0, 0.95, 0.30), "Spine1": (0, 0.93, 0.36), "Neck": (0, 0.90, 0.44),
    "LeftArm": (-0.28, -0.72, -0.63), "LeftForeArm": (-0.14, -0.72, -0.68),  # arms swing back
})
JUMP_APEX = _mirror({
    "Spine": (0, 0.98, -0.18), "Spine1": (0, 0.97, -0.22), "Neck": (0, 0.93, -0.36),
    "LeftShoulder": (0.35, 0.90, 0.0),
    "LeftArm": (0.42, 0.88, 0.22), "LeftForeArm": (0.18, 0.96, 0.22),  # arms up at apex
})
JUMP_LAND = _mirror({
    "Spine": (0, 0.93, 0.36), "Spine1": (0, 0.92, 0.39), "Neck": (0, 0.88, 0.47),
    "LeftArm": (0.22, -0.84, 0.50), "LeftForeArm": (0.35, 0.18, 0.92),  # absorb landing
})

# Walk-start: smooth transition from idle into the first stride.
# She leans forward slightly, weight shifts to the leading foot.
WALK_START_LEAN = _mirror({
    "Spine": (0, 0.98, -0.18), "Spine1": (0, 0.97, -0.22), "Neck": (0, 0.95, -0.30),
    "LeftArm": (-0.22, -0.84, 0.50), "LeftForeArm": (-0.10, -0.88, 0.47),
    "RightArm": (0.28, -0.80, 0.53), "RightForeArm": (0.12, -0.86, 0.50),
})
# Walk-stop: deceleration lean-back as she settles into idle.
WALK_STOP_SETTLE = _mirror({
    "Spine": (0, 0.99, 0.12), "Spine1": (0, 0.99, 0.10), "Neck": (0, 0.98, 0.18),
    **HANG_L,
})

# name -> keys [(time ms, targets or None for her neutral idle pose)]
MOVES: dict[str, list[tuple[float, dict | None]]] = {
    "bow": [(0, None), (600, BOW), (1100, BOW), (1800, None)],
    "thankYou": [(0, None), (500, THANKS), (1300, THANKS), (1900, None)],
    "stretch": [(0, None), (900, STRETCH), (1800, STRETCH), (2700, None)],
    "shrug": [(0, None), (350, SHRUG), (900, SHRUG), (1400, None)],
    "proud": [(0, None), (700, PROUD)],  # holds
    "sulk": [(0, None), (800, SULK)],  # holds
    "tiltHead": [(0, None), (450, TILT_HEAD), (1100, TILT_HEAD), (1600, None)],
    "celebrate": [(0, None), (500, CELEBRATE_1), (900, CELEBRATE_2), (1300, CELEBRATE_1), (1800, None)],
    "thoughtful": [(0, None), (700, THOUGHTFUL)],  # holds
    "talk": [(0, None), (450, TALK_1), (950, TALK_2), (1450, TALK_1), (1950, None)],
    "apology": [(0, None), (600, APOLOGY), (1300, APOLOGY), (1900, None)],
    "jump": [(0, None), (200, JUMP_CROUCH), (550, JUMP_APEX), (900, JUMP_LAND), (1300, None)],
    "walkStart": [(0, None), (300, WALK_START_LEAN)],
    "walkStop": [(0, None), (350, WALK_STOP_SETTLE), (700, None)],
}


def _ease(keys: list[tuple[float, dict | None]], step_ms: float = 100.0) -> list[tuple[float, dict | None, float]]:
    """Key poses -> (time, pose A, pose B, blend) samples every step_ms, eased
    (smoothstep) between keys, so the qad's linear interpolation still reads
    as a smooth move."""
    out = []
    for (t0, a), (t1, b) in zip(keys, keys[1:]):
        n = max(1, int(round((t1 - t0) / step_ms)))
        for i in range(n):
            x = i / n
            out.append((t0 + (t1 - t0) * x, a, b, x * x * (3 - 2 * x)))
    t, last = keys[-1]
    out.append((t, last, last, 0.0))
    return out


def build(bones, order, root, base) -> dict[str, tuple[list[float], list[dict]]]:
    S._CHILD.clear()
    S._CHILD.update(CHILD)
    neutral = S.build_pose(bones, order, root, base, {}, 0.0)
    clips = {}
    for name, keys in MOVES.items():
        cache: dict[int, dict] = {}

        def pose(targets):
            if targets is None:
                return neutral
            if id(targets) not in cache:
                cache[id(targets)] = S.build_pose(bones, order, root, base, targets, 0.0)
            return cache[id(targets)]

        times, poses = [], []
        for t, a, b, x in _ease(keys):
            pa, pb = pose(a), pose(b)
            poses.append({bone: R.slerp(pa[bone], pb[bone], x) for bone in order})
            times.append(t)
        clips[name] = (times, poses)
    return clips


def main() -> int:
    bones = R.parse_skeleton(R.MICHELLE_QML)
    root = R.armature_rotation(R.MICHELLE_QML)
    order = R.topo(bones)
    base = {b: bones[b][2] for b in bones}
    for b in bones:
        path = R.MICHELLE_ANIM / f"mixamorig_{b}_rotation_idle.qad"
        if path.exists():
            base[b] = np.array(R.read_qad(path)[1][0][2])
    hips = R.read_qad(R.MICHELLE_ANIM / "mixamorig_Hips_position_idle.qad")[1][0][2]

    for name, (times, poses) in build(bones, order, root, base).items():
        for stale in R.MICHELLE_ANIM.glob(f"mixamorig_*_{name}.qad"):
            stale.unlink()
        prev: dict[str, np.ndarray] = {}
        for b in order:
            keys = []
            for t, pose in zip(times, poses):
                q = pose[b] / np.linalg.norm(pose[b])
                if b in prev and np.dot(prev[b], q) < 0:
                    q = -q
                prev[b] = q
                keys.append((t, list(q)))
            R.write_qad(R.MICHELLE_ANIM / f"mixamorig_{b}_rotation_{name}.qad", R.QAD_QUAT, keys)
        R.write_qad(R.MICHELLE_ANIM / f"mixamorig_Hips_position_{name}.qad", R.QAD_VEC3,
                    [(t, list(hips)) for t in times])
        print(f"{name:9s} {len(order)} bones, {len(times)} keys over {times[-1]:.0f} ms")

    R.write_timelines(list(bones))
    blend_3d_models.convert(R.MICHELLE_QML)
    print(f"rewrote {R.MICHELLE_QML.name} timelines and its blend")
    return 0


if __name__ == "__main__":
    sys.exit(main())

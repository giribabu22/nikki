"""Import a motion exported from the physics sandbox (../nikki-sim,
scripts/export_motion.py) as a Michelle clip.

The export holds, per frame, each bone's world direction on the simulated
body plus the same bones' T-pose directions. Both rigs rest in a T-pose, so
each bone gets the rotation that takes its sim T-pose direction to the
frame's direction, applied to Michelle's own T-pose bone -- that keeps
bones the two rigs define slightly differently (neck -> head) from tilting.
Bones are then aimed with make_michelle_sit.build_pose, exactly like the
hand-built sit clips.

Writes  nikki/assets/3d/michelle/animations/mixamorig_<Bone>_{rotation,position}_<name>.qad
records the clip in animations/sim_clips.json (so later runs of the other
clip scripts keep it), then regenerates Michelle.qml's timelines and blend.

Run:   python scripts/import_sim_clip.py ../nikki-sim/exports/simWalk.json [--action sim_walk]
Check: python scripts/render_avatar.py michelle sim_walk --out <dir>
Remove: python scripts/import_sim_clip.py --remove simWalk
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import blend_3d_models  # noqa: E402
import make_michelle_sit as S  # noqa: E402
import retarget_michelle_clips as R  # noqa: E402


def _unit(v) -> np.ndarray:
    v = np.asarray(v, dtype=float)
    return v / np.linalg.norm(v)


def michelle_rest_dirs(bones, order, root) -> dict[str, np.ndarray]:
    """World direction of every aimed bone in Michelle's bind (T-) pose."""
    g = R.globals_of(bones, order, root, {b: bones[b][2] for b in bones})
    return {b: _unit(R.qrot(g[b], bones[c][1])) for b, c in S._CHILD.items() if b in bones and c in bones}


def _hips_world_rest(bones, root) -> np.ndarray:
    return R.qrot(root, bones["Hips"][1])


def convert(clip: dict, bones, order, root) -> tuple[list[float], list[dict], list[np.ndarray]]:
    rest_m = michelle_rest_dirs(bones, order, root)
    rest_s = {b: _unit(v) for b, v in clip["rest_dirs"].items()}
    base = {b: bones[b][2] for b in bones}
    hips_rest = _hips_world_rest(bones, root)
    k = hips_rest[1] / clip["rest_hip_height_m"]  # metres -> Michelle's units
    times, poses, hips = [], [], []
    for f in clip["frames"]:
        targets = {}
        for b, d in f["dirs"].items():
            if b in rest_m and b in rest_s:
                q = S._rotation_between(rest_s[b], d)
                targets[b] = tuple(R.qrot(q, rest_m[b]))
        poses.append(S.build_pose(bones, order, root, base, targets, 0.0))
        h = np.array(f["hips_m"]) * k
        hips.append(R.qrot(R.qinv(root), np.array([hips_rest[0] + h[0], h[1], hips_rest[2] + h[2]])))
        times.append(float(f["t_ms"]))
    return times, poses, hips


def _registry() -> list[dict]:
    path = R.SIM_CLIPS_FILE
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else []


def _save_registry(items: list[dict]) -> None:
    if not items:
        R.SIM_CLIPS_FILE.unlink(missing_ok=True)
        return
    R.SIM_CLIPS_FILE.write_text(json.dumps(items, indent=2) + "\n", encoding="utf-8")


def _rewrite(bones) -> None:
    R.TIMELINES[:] = [t for t in R.TIMELINES if not t[0].startswith("sim")] + R.sim_timelines()
    R.write_timelines(list(bones))
    blend_3d_models.convert(R.MICHELLE_QML)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("export", nargs="?", type=Path)
    ap.add_argument("--action", help="action name the app plays it under (default: snake_case of the clip name)")
    ap.add_argument("--once", action="store_true", help="force one-shot action (loop=False)")
    ap.add_argument("--remove", metavar="NAME")
    args = ap.parse_args()
    bones = R.parse_skeleton(R.MICHELLE_QML)
    root = R.armature_rotation(R.MICHELLE_QML)
    order = R.topo(bones)

    if args.remove:
        for p in R.MICHELLE_ANIM.glob(f"mixamorig_*_{args.remove}.qad"):
            p.unlink()
        _save_registry([c for c in _registry() if c["suffix"] != args.remove])
        _rewrite(bones)
        print(f"removed {args.remove}")
        return 0
    if args.export is None:
        ap.error("give an export .json or --remove NAME")

    clip = json.loads(args.export.read_text(encoding="utf-8"))
    name = clip["name"]
    if not name.startswith("sim"):
        sys.exit("sandbox clip names must start with 'sim' (keeps them apart from the hand-made clips)")
    action = args.action or "".join("_" + c.lower() if c.isupper() else c for c in name).lstrip("_")
    # Built-in timeline names in Michelle.qml that would collide if a sim clip reuses them:
    builtin_timeline_names = {t[0] for t in R.TIMELINES if not t[0].startswith("sim")}
    if action in builtin_timeline_names and not action.startswith("sim_"):
        action = f"sim_{action}"
    times, poses, hips = convert(clip, bones, order, root)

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
                [(t, list(h)) for t, h in zip(times, hips)])

    items = [c for c in _registry() if c["suffix"] != name]
    is_loop = False if args.once else bool(clip.get("loop", True))
    items.append({"suffix": name, "action": action, "loop": is_loop,
                  "source": clip.get("source"), "physics": bool(clip.get("physics"))})
    _save_registry(items)
    _rewrite(bones)
    print(f"{name}: {len(order)} bones, {len(times)} keys over {times[-1]:.0f} ms -> action '{action}'")
    return 0


if __name__ == "__main__":
    sys.exit(main())

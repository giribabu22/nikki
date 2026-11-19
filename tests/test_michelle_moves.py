from pathlib import Path

from nikki.avatar import avatar_3d

ANIM = Path(__file__).resolve().parent.parent / "nikki" / "assets" / "3d" / "michelle" / "animations"
QML = ANIM.parent / "Michelle.qml"

# action -> (clip it now plays, file suffix written by scripts/make_michelle_moves.py)
MOVES = {
    "bow": ("bow", "bow"), "thank_you": ("thank_you", "thankYou"), "stretch": ("stretch", "stretch"),
    "shrug": ("shrug", "shrug"), "proud": ("proud", "proud"), "sulk": ("sulk", "sulk"), "grumpy": ("sulk", "sulk"),
    "tilt_head": ("tilt_head", "tiltHead"), "tease": ("tilt_head", "tiltHead"),
    "celebrate": ("celebrate", "celebrate"), "thoughtful": ("thoughtful", "thoughtful"),
    "talk": ("talk", "talk"), "apology": ("apology", "apology"),
    "walk_start": ("walk_start", "walkStart"), "walk_stop": ("walk_stop", "walkStop"),
}


def test_borrowing_actions_now_have_their_own_clip():
    actions = avatar_3d._ACTIONS["michelle"]
    for action, (clip, suffix) in MOVES.items():
        assert actions[action] == clip, action
        assert (ANIM / f"mixamorig_Spine_rotation_{suffix}.qad").exists()
        assert f'node.currentAction === "{clip}"' in QML.read_text(encoding="utf-8")


def test_one_shot_moves_hand_back_to_idle_and_stances_hold():
    ending = avatar_3d._SELF_ENDING["michelle"]
    assert {"bow", "thank_you", "stretch", "shrug", "tilt_head", "tease", "celebrate", "talk", "apology", "jump", "bounce", "walk_start", "walk_stop"} <= ending
    assert not {"proud", "sulk", "thoughtful"} & ending  # held until she's told otherwise


def test_walk_plays_the_physics_trained_clip():
    import json

    assert avatar_3d._ACTIONS["michelle"]["walk"] == "sim_walk"
    registry = json.loads((ANIM / "sim_clips.json").read_text(encoding="utf-8"))
    walk = next(c for c in registry if c["action"] == "sim_walk")
    assert walk["physics"] and walk["loop"]
    assert (ANIM / "mixamorig_LeftUpLeg_rotation_simWalk.qad").exists()
    assert 'node.currentAction === "sim_walk"' in QML.read_text(encoding="utf-8")


def test_physical_reactions_play_physics_trained_clips():
    import json

    actions = avatar_3d._ACTIONS["michelle"]
    assert actions["jump"] == "sim_jump"
    assert actions["bounce"] == "sim_jump"
    assert actions["land"] == "sim_land_soft"
    assert actions["land_soft"] == "sim_land_soft"
    assert actions["land_hard"] == "sim_land_hard"
    assert actions["stumble"] == "sim_stumble_back"
    assert actions["stumble_side"] == "sim_stumble_side"

    ending = avatar_3d._SELF_ENDING["michelle"]
    assert {"sim_jump", "sim_land_soft", "sim_land_hard", "sim_stumble_back", "sim_stumble_side"} <= ending

    registry = json.loads((ANIM / "sim_clips.json").read_text(encoding="utf-8"))
    for expected in ("sim_jump", "sim_land_soft", "sim_land_hard", "sim_stumble_back", "sim_stumble_side"):
        clip = next(c for c in registry if c["action"] == expected)
        assert clip["physics"] and not clip["loop"]
        suffix = clip["suffix"]
        assert (ANIM / f"mixamorig_LeftUpLeg_rotation_{suffix}.qad").exists()
        assert f'node.currentAction === "{expected}"' in QML.read_text(encoding="utf-8")

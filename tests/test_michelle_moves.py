from pathlib import Path

from nikki.avatar import avatar_3d

ANIM = Path(__file__).resolve().parent.parent / "nikki" / "assets" / "3d" / "michelle" / "animations"
QML = ANIM.parent / "Michelle.qml"

# action -> (clip it now plays, file suffix written by scripts/make_michelle_moves.py)
MOVES = {"bow": ("bow", "bow"), "thank_you": ("thank_you", "thankYou"), "stretch": ("stretch", "stretch"),
         "shrug": ("shrug", "shrug"), "proud": ("proud", "proud"), "sulk": ("sulk", "sulk"), "grumpy": ("sulk", "sulk")}


def test_borrowing_actions_now_have_their_own_clip():
    actions = avatar_3d._ACTIONS["michelle"]
    for action, (clip, suffix) in MOVES.items():
        assert actions[action] == clip, action
        assert (ANIM / f"mixamorig_Spine_rotation_{suffix}.qad").exists()
        assert f'node.currentAction === "{clip}"' in QML.read_text(encoding="utf-8")


def test_one_shot_moves_hand_back_to_idle_and_stances_hold():
    ending = avatar_3d._SELF_ENDING["michelle"]
    assert {"bow", "thank_you", "stretch", "shrug"} <= ending
    assert not {"proud", "sulk"} & ending  # held until she's told otherwise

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


def test_turn_left_plays_physics_clip():
    import json

    assert avatar_3d._ACTIONS["michelle"]["turn_left"] == "sim_turn_left"
    registry = json.loads((ANIM / "sim_clips.json").read_text(encoding="utf-8"))
    turn = next(c for c in registry if c["action"] == "sim_turn_left")
    assert turn["physics"] and turn["loop"]
    assert (ANIM / "mixamorig_LeftUpLeg_rotation_simTurnLeft.qad").exists()
    assert 'node.currentAction === "sim_turn_left"' in QML.read_text(encoding="utf-8")


def test_wander_uses_michelle_transitions():
    from unittest.mock import MagicMock
    from nikki.ui.ui_wander import WanderMixin

    class DummyCompanion(WanderMixin):
        def __init__(self):
            self._facing = 1
            self._is_wandering = False
            self._walk_origin = None
            self._reversed = False
            self._reverse_roll = None
            self._turning = False
            self._action = "idle"
            self._avatar_driver = MagicMock()
            self._avatar_driver.model = "michelle"
            self._actions_played = []
            self._director = None
            self._following = False
            self._peeking_icons = False
            self._pending_window_peek = False
            self._pending_window_sit = False
            self._pending_quiet_sit = False
            self._stood_up_at = 0.0
            self._companion_active = lambda: False
            self._activity_style = MagicMock()
            self._activity_style.return_value.pause = 1.0
            self._activity_style.return_value.sit = 0.0
            self._personality = MagicMock()
            self._personality.wander_pause_factor.return_value = 1.0
            self._personality.sit_chance_factor.return_value = 0.0
            self._sitting = False
            self.mood = "happy"
            self._wander_timer = MagicMock()

        def _walk_clip(self):
            return ["f1", "f2"]

        def pos(self):
            from PySide6.QtCore import QPoint
            return QPoint(0, 0)

        def _set_action(self, name, frames, on_done=None):
            self._action = name
            self._actions_played.append(name)
            if on_done:
                on_done()

    c = DummyCompanion()
    # 1. Walk in same direction -> should start with walk_start, then walk
    c._begin_walk(new_facing=1)
    assert c._actions_played == ["walk_start", "walk"]
    assert c._action == "walk"

    # 2. Finish wander -> should ease out with walk_stop, then idle
    c._actions_played.clear()
    c._finish_wander()
    assert c._actions_played == ["walk_stop", "idle"]
    assert c._action == "idle"

    # 3. Turning left (facing goes from 1 to -1) -> should play turn_left -> walk_start -> walk
    c._actions_played.clear()
    c._begin_walk(new_facing=-1)
    assert c._actions_played == ["turn_left", "walk_start", "walk"]
    assert c._facing == -1



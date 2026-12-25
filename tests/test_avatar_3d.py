"""Tests for nikki/avatar/avatar_3d.py's pet-state -> 3D scene mapping
(AvatarDriver) and the 3D model preference in appearance.py. No QML is
loaded; the scene files are only read as text."""
import random
import re

import pytest

from nikki.avatar import avatar_3d
from nikki.avatar.appearance import AVATAR_3D_MODELS, Appearance
from nikki.avatar.avatar_3d import AvatarDriver, canonical_model

MODEL_QML = {
    "michelle": avatar_3d.SCENE_DIR / "michelle" / "Michelle.qml",
    "human": avatar_3d.SCENE_DIR / "clonex" / "Clonex.qml",
    "girl": avatar_3d.SCENE_DIR / "mira" / "Mira.qml",
    "robot": avatar_3d.SCENE_DIR / "robot" / "RobotExpressive.qml",
}


def _frame(driver, **state):
    base = dict(action="idle", status="idle", facing=1, tilt=0.0, hop=0.0, voice_live=False, mouth_open=False, playing=None)
    base.update(state)
    return driver.frame(**base)


def test_appearance_lists_the_same_models_as_the_menu():
    assert AVATAR_3D_MODELS == tuple(key for key, _label in avatar_3d.MODELS)
    assert AVATAR_3D_MODELS[0] == avatar_3d.DEFAULT_MODEL


@pytest.mark.parametrize("model", AVATAR_3D_MODELS)
def test_every_mapped_action_is_one_the_model_plays(model):
    path = MODEL_QML[model]
    blend_path = path.parent / f"{path.stem}Blend.qml"
    if blend_path.is_file():
        path = blend_path
    if not path.is_file():
        pytest.skip(f"{path.name} not present")
    text = path.read_text(encoding="utf-8")
    known = set(re.findall(r'currentAction === "(\w+)"', text)) | set(re.findall(r'"(\w+)":\s*clip_\w+_timeline', text))
    mapped = set(avatar_3d._ACTIONS[model].values()) | avatar_3d._SELF_ENDING[model]
    if model in avatar_3d.PERCH_ACTION:
        mapped.add(avatar_3d.PERCH_ACTION[model])
    assert mapped <= known, mapped - known


@pytest.mark.parametrize("name,expected", [("clonex", "human"), ("Mira", "girl"), ("roubit", "robot"), ("", "robot"), ("nope", "robot")])
def test_canonical_model(name, expected):
    assert canonical_model(name) == expected


def test_first_frame_sends_everything_then_only_changes():
    d = AvatarDriver("michelle")
    first = _frame(d)
    assert first["action"] == "idle" and first["facing"] == 1 and first["travelling"] is False and first["compact"] is True
    assert _frame(d) == {}
    assert _frame(d, facing=-1) == {"facing": -1}


def test_walking_turns_her_side_on():
    d = AvatarDriver("robot")
    _frame(d)
    assert _frame(d, action="walk") == {"action": "Walking", "travelling": True}


def test_a_turn_clip_turns_her_body_the_other_way():
    d = AvatarDriver("michelle")
    _frame(d, facing=1)
    assert _frame(d, action="turn", facing=1)["facing"] == -1
    assert _frame(d, action="idle", facing=1)["facing"] == 1


def test_unmapped_pet_actions_play_idle():
    d = AvatarDriver("human")
    _frame(d)
    assert "action" not in _frame(d, action="curious")


def test_a_self_ending_gesture_is_let_finish():
    d = AvatarDriver("michelle")
    _frame(d)
    assert _frame(d, action="wave")["action"] == "wave"
    assert "action" not in _frame(d, action="idle", playing="wave")
    assert _frame(d, action="idle", playing="idle") == {"action": "idle"}


def test_walking_interrupts_a_gesture_right_away():
    d = AvatarDriver("michelle")
    _frame(d)
    _frame(d, action="wave")
    assert _frame(d, action="walk", playing="wave")["action"] == d.action_for("walk")


def test_robot_gestures_now_finish_by_themselves_and_are_let_finish():
    d = AvatarDriver("robot")
    _frame(d)
    _frame(d, action="wave")
    assert "action" not in _frame(d, action="idle", playing="Wave")
    assert _frame(d, action="idle", playing="Idle") == {"action": "Idle"}


def test_seated_she_stays_seated_until_she_stands():
    d = AvatarDriver("robot")
    _frame(d)
    assert _frame(d, action="sit_down")["action"] == "Sitting"
    assert "action" not in _frame(d, action="sitting", playing="Sitting")
    assert _frame(d, action="stand_up", playing="Sitting")["action"] == "Standing"


def test_a_requested_nod_bumps_the_nod_count():
    d = AvatarDriver("michelle")
    _frame(d)
    d.nod(5.0)
    assert _frame(d, now=5.1)["nodCount"] == 1


def test_her_voice_starting_nods_into_the_line_and_pulses_the_glow():
    d = AvatarDriver("michelle")
    _frame(d)
    started = _frame(d, voice_live=True, mouth_open=True)
    assert started == {"action": "talk", "voiceLevel": 1.0, "talkBob": 3.5}
    assert _frame(d, voice_live=True, mouth_open=False, playing="talk") == {"voiceLevel": 0.4, "talkBob": 0.0}
    assert _frame(d, voice_live=False, playing="idle") == {"action": "idle", "voiceLevel": 0.0}


def test_a_line_with_its_own_body_action_does_not_also_nod():
    d = AvatarDriver("michelle")
    _frame(d)
    assert _frame(d, action="cheer", voice_live=True)["action"] == "cheer"


def test_models_without_a_talk_gesture_only_glow():
    d = AvatarDriver("robot")
    _frame(d)
    assert _frame(d, voice_live=True, mouth_open=True) == {"voiceLevel": 1.0, "talkBob": 3.5}


def test_only_listening_and_thinking_reach_the_scene_glow():
    d = AvatarDriver("girl")
    _frame(d)
    assert _frame(d, status="listening") == {"avatarStatus": "listening"}
    assert _frame(d, status="speaking") == {"avatarStatus": "idle"}


def test_avatar_3d_model_persists_and_rejects_unknown(tmp_path):
    path = tmp_path / "appearance.json"
    a = Appearance(path=path)
    assert a.avatar_mode == "2d"
    assert a.avatar_3d_model == "robot"
    a.set_avatar_3d_model("robot")
    a.set_avatar_3d_model("dragon")
    assert Appearance(path=path).avatar_3d_model == "robot"


def test_corrupt_avatar_3d_model_falls_back(tmp_path):
    path = tmp_path / "appearance.json"
    path.write_text('{"avatar_3d_model": "removed-model"}')
    assert Appearance(path=path).avatar_3d_model == "robot"


from nikki.avatar import avatar_3d as a3


def _look(d, **state):
    out = _frame(d, **state)
    return d._sent["lookYaw"], d._sent["lookPitch"], out


def test_eye_contact_turns_her_head_to_cancel_her_body_angle():
    d = AvatarDriver("michelle")
    d._next_gaze_break = 1e9
    yaw, pitch, _ = _look(d, look="user", facing=1, now=1.0)
    assert yaw == -a3._BODY_YAW["michelle"] and pitch == a3.EYE_CONTACT_PITCH
    yaw, _, _ = _look(d, look="user", facing=-1, now=1.1)
    assert yaw == a3._BODY_YAW["michelle"]


def test_holding_eye_contact_she_glances_aside_now_and_then():
    d = AvatarDriver("michelle", rng=random.Random(1))
    yaws = {_look(d, look="user", now=t / 10)[0] for t in range(0, 300)}
    assert len(yaws) >= 2


def test_she_follows_the_cursor_within_limits():
    d = AvatarDriver("michelle")
    right, _, _ = _look(d, look="cursor", cursor=(500.0, 0.0), now=1.0)
    left, _, _ = _look(d, look="cursor", cursor=(-500.0, 0.0), now=1.1)
    assert right > 0 > left
    far, up, _ = _look(d, look="cursor", cursor=(-1e6, -1e6), now=1.2)
    assert far == -a3.HEAD_YAW_LIMIT and up == 30.0


def test_near_cursor_only_tracks_when_the_pointer_is_close():
    d = AvatarDriver("michelle")
    near, _, _ = _look(d, look="near_cursor", cursor=(200.0, 0.0), now=1.0)
    far, _, _ = _look(d, look="near_cursor", cursor=(2000.0, 0.0), now=1.1)
    assert near != 0.0 and far == 0.0


def test_thinking_she_looks_up_and_away():
    d = AvatarDriver("michelle")
    yaw, pitch, _ = _look(d, look="user", status="thinking", facing=1, now=1.0)
    assert pitch >= a3.THINK_AWAY[1] - 1 and yaw < -a3._BODY_YAW["michelle"]


def test_listening_she_nods_when_you_pause():
    d = AvatarDriver("michelle")
    t = 0.0
    for _ in range(15):
        _frame(d, status="listening", mic_level=0.6, now=t)
        t += 0.1
    assert d._sent["nodCount"] == 0
    for _ in range(8):
        _frame(d, status="listening", mic_level=0.02, now=t)
        t += 0.1
    assert d._sent["nodCount"] == 1


def test_no_nod_for_a_cough_or_while_not_listening():
    d = AvatarDriver("michelle")
    _frame(d, status="listening", mic_level=0.6, now=0.0)
    _frame(d, status="listening", mic_level=0.0, now=1.0)
    assert d._sent["nodCount"] == 0
    for t in range(20):
        _frame(d, status="idle", mic_level=0.6 if t < 15 else 0.0, now=t / 10)
    assert d._sent["nodCount"] == 0


def test_her_head_lifts_with_each_syllable():
    d = AvatarDriver("michelle")
    assert _frame(d, voice_live=True, mouth_open=True)["talkBob"] == a3.TALK_BOB
    assert _frame(d, voice_live=True, mouth_open=False)["talkBob"] == 0.0


def test_mood_shows_in_posture_and_pace():
    d = AvatarDriver("michelle")
    _frame(d, mood="sleepy", look="ahead")
    sleepy = (d._sent["lookPitch"], d._sent["tempo"])
    _frame(d, mood="excited", look="ahead")
    excited = (d._sent["lookPitch"], d._sent["tempo"])
    assert sleepy[0] < 0 < excited[0] and sleepy[1] < 1.0 < excited[1]
    _frame(d, mood="curious", facing=-1)
    assert d._sent["lookRoll"] < 0


def test_every_mode_names_a_look_the_driver_knows():
    from nikki.avatar import director
    looks = {p.look for p in director.PROFILES.values()}
    assert looks <= {"user", "cursor", "near_cursor", "ahead", "down"}


def test_robot_driver_emits_expression_weights_and_prefers_line_expression():
    from nikki.avatar import expressions

    robot = AvatarDriver("robot")
    first = _frame(robot, mood="grumpy")
    assert first["expressionAngry"] == pytest.approx(0.75)
    assert first["expressionSurprised"] == 0.0
    assert first["expressionSad"] == 0.0

    assert _frame(robot, mood="grumpy", expression="shocked") == {
        "expressionAngry": 0.0,
        "expressionSurprised": 1.0,
    }
    assert _frame(robot, mood="happy", expression="happy") == {
        "lookPitch": 3.0,
        "lookRoll": 4.0,
        "tempo": 1.05,
        "mood": "happy",
        "expressionSurprised": 0.0,
    }

    michelle = AvatarDriver("michelle")
    first_m = _frame(michelle, mood="angry")
    assert not any(k in first_m for k in expressions.PROPERTY_FOR.values())


def test_expressions_weights_scale_and_clamp():
    from nikki.avatar import expressions

    assert expressions.weights_for("sad", intensity=0.5) == {"angry": 0.0, "surprised": 0.0, "sad": 0.45}
    assert expressions.weights_for("angry", intensity=2.0) == {"angry": 1.0, "surprised": 0.0, "sad": 0.0}
    assert expressions.weights_for("unknown") == {"angry": 0.0, "surprised": 0.0, "sad": 0.0}


def test_robot_scene_and_model_wire_expression_morph_targets():
    from nikki.avatar import expressions

    scene = avatar_3d.ROBOT_SCENE_FILE.read_text(encoding="utf-8")
    for prop in expressions.PROPERTY_FOR.values():
        assert f"property real {prop}: 0.0" in scene
        assert f"{prop}: root.{prop}" in scene

    for qml_path in (
        avatar_3d.SCENE_DIR / "robot" / "RobotExpressive.qml",
        avatar_3d.SCENE_DIR / "robot" / "RobotExpressiveBlend.qml",
    ):
        text = qml_path.read_text(encoding="utf-8")
        for prop in expressions.PROPERTY_FOR.values():
            assert f"property real {prop}: 0.0" in text
            assert f"clipWeight + node.{prop}" in text
        assert 'property: "clipWeight"' in text


def test_michelle_really_sits_instead_of_playing_her_sad_pose():
    d = avatar_3d.AvatarDriver("michelle")
    assert _frame(d, action="sit_down")["action"] == "sit"
    assert "action" not in _frame(d, action="sitting", playing="sit")
    assert _frame(d, action="sleepy")["action"] == "sit_sleep"
    assert _frame(d, action="sad")["action"] == "pose"


def test_michelle_seated_clips_breathe_and_the_scene_frames_them():
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
    import retarget_michelle_clips as R

    anim = avatar_3d.SCENE_DIR / "michelle" / "animations"
    for clip in ("sit", "sitSleep"):
        _mtype, keys = R.read_qad(anim / f"mixamorig_Spine1_rotation_{clip}.qad")
        assert len(keys) == 3 and keys[0][2] != keys[1][2]
        _mtype, hips = R.read_qad(anim / f"mixamorig_Hips_position_{clip}.qad")
        assert abs(hips[0][2][2]) < 30
    scene = (avatar_3d.SCENE_DIR / "michelle" / "MichelleDesktopScene.qml").read_text(encoding="utf-8")
    assert "seated ? 0.75 : 1.01" in scene


def test_robot_feet_ride_the_ends_of_their_legs():
    text = (avatar_3d.SCENE_DIR / "robot" / "RobotExpressiveBlend.qml").read_text(encoding="utf-8")
    assert "position: bone.mapPositionFromScene(lowerLeg_L_end.scenePosition)" in text
    assert "position: bone.mapPositionFromScene(lowerLeg_R_end.scenePosition)" in text
    for foot in ("foot_L", "foot_R"):
        assert f"target: {foot}\n            property: \"position\"" not in text
        assert f"target: {foot}\n            property: \"rotation\"" in text


def test_blend_generator_attaches_followers_and_leaves_other_models_alone():
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
    import blend_3d_models as blend

    def foot(side):
        return (
            "    Node {\n"
            f"        id: foot_{side}\n"
            f"        objectName: \"Foot.{side}\"\n"
            "        position: Qt.vector3d(1, 2, 3)\n"
            "    }\n"
            "    Timeline {\n"
            "        KeyframeGroup {\n"
            f"            target: foot_{side}\n"
            "            property: \"position\"\n"
            f"            keyframeSource: \"animations/foot_{side}_position_1.qad\"\n"
            "        }\n"
            "        KeyframeGroup {\n"
            f"            target: foot_{side}\n"
            "            property: \"rotation\"\n"
            f"            keyframeSource: \"animations/foot_{side}_rotation_1.qad\"\n"
            "        }\n"
            "    }\n"
        )

    sample = foot("L") + foot("R")
    out = blend._attach_followers(sample, "RobotExpressive.qml")
    for side in ("L", "R"):
        assert f"position: bone.mapPositionFromScene(lowerLeg_{side}_end.scenePosition)" in out
        assert f"foot_{side}_position_1.qad" not in out and f"foot_{side}_rotation_1.qad" in out
    assert blend._attach_followers(sample, "Michelle.qml") == sample


def test_sitting_on_a_window_edge_plays_the_perch_pose():
    d = avatar_3d.AvatarDriver("michelle")
    assert _frame(d, action="sitting")["action"] == "sit"
    d = avatar_3d.AvatarDriver("michelle")
    assert _frame(d, action="sitting", perched=True)["action"] == "perch"
    assert _frame(d, action="idle", perched=True)["action"] == "idle"
    robot = avatar_3d.AvatarDriver("robot")
    assert _frame(robot, action="sitting", perched=True)["action"] == "Sitting"


def test_the_perch_pose_is_in_michelles_model_and_has_a_seat_line():
    text = (avatar_3d.SCENE_DIR / "michelle" / "MichelleBlend.qml").read_text(encoding="utf-8")
    assert '"perch": clip_perch_timeline' in text
    assert 0.0 < avatar_3d.PERCH_DANGLE["michelle"] < 0.6


def test_all_physical_simulation_actions_mapped_for_michelle():
    actions = avatar_3d._ACTIONS["michelle"]
    required_sim_actions = [
        "dance", "sim_dance", "run", "sim_run", "walk",
        "jump", "sim_jump", "balance", "sim_balance",
        "land", "land_soft", "land_hard", "sim_land_soft", "sim_land_hard",
        "stumble", "stumble_back", "stumble_side", "sim_stumble_back", "sim_stumble_side"
    ]
    for action in required_sim_actions:
        assert action in actions, f"Missing mapping for '{action}' in michelle"


def test_simulation_reactions_are_self_ending_so_they_never_freeze():
    self_ending = avatar_3d._SELF_ENDING["michelle"]
    required_oneshots = [
        "sim_jump", "sim_land_soft", "sim_land_hard",
        "sim_stumble_back", "sim_stumble_side", "sim_balance"
    ]
    for action in required_oneshots:
        assert action in self_ending, f"Action '{action}' must be self-ending"


@pytest.mark.parametrize("model", ["human", "girl", "robot"])
def test_all_models_have_graceful_simulation_fallbacks(model):
    actions = avatar_3d._ACTIONS[model]
    for key in ("jump", "land", "land_soft", "land_hard", "stumble", "stumble_back", "stumble_side", "balance"):
        assert key in actions, f"Model '{model}' missing fallback for '{key}'"


def test_desktop_scene_camera_framing_preserves_scale_across_models():
    text = (avatar_3d.SCENE_DIR / "michelle" / "MichelleDesktopScene.qml").read_text(encoding="utf-8")
    assert "compactDistance: 2.40" in text
    assert "seated ? 0.75 : 1.01" in text

    clonex_text = (avatar_3d.SCENE_DIR / "clonex" / "ClonexDesktopScene.qml").read_text(encoding="utf-8")
    assert "compactDistance: 2.32" in clonex_text

    robot_text = (avatar_3d.SCENE_DIR / "robot" / "RobotDesktopScene.qml").read_text(encoding="utf-8")
    assert "compactDistance: 8.52" in robot_text



def _painted_parts(scene_ready):
    from types import SimpleNamespace

    from PySide6.QtWidgets import QApplication, QWidget

    from nikki.avatar.ui_animation import AnimationMixin

    QApplication.instance() or QApplication([])
    drawn = []

    class _Pet(AnimationMixin, QWidget):
        status = "idle"
        _use_sprites = True
        _action_frames = [object()]
        _drag_offset = None
        _falling = False
        _facing = 1

        def _paint_hand_play_marker(self, _p):
            drawn.append("marker")

        def _paint_ground_shadow(self, _p):
            drawn.append("shadow")

        def _paint_sprite(self, _p, **_k):
            drawn.append("2d sprite")

        def _playing_dead(self):
            return False

        def _bounce_offset(self):
            return 0

        def _celebrating(self):
            return False

    pet = _Pet()
    pet._avatar_3d = SimpleNamespace(scene_ready=scene_ready) if scene_ready is not None else None
    pet.resize(96, 104)
    pet.grab()
    return drawn


def test_no_2d_sprite_flashes_while_the_3d_model_loads():
    assert "2d sprite" not in _painted_parts(scene_ready=False)
    assert _painted_parts(scene_ready=False) == []


def test_2d_sprite_still_draws_when_there_is_no_3d_model():
    assert "2d sprite" in _painted_parts(scene_ready=None)


def test_ready_3d_model_does_not_draw_the_2d_sprite():
    assert "2d sprite" not in _painted_parts(scene_ready=True)

"""Tests for 3D props (Chair, Phone, Ball), CloneX natural actions, and new intent matching."""
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlComponent, QQmlEngine

from nikki.automation import command_intents


def _get_qml_engine():
    app = QGuiApplication.instance() or QGuiApplication([])
    engine = QQmlEngine()
    return app, engine


def test_props_qml_compilation():
    _, engine = _get_qml_engine()
    for prop in ["Chair.qml", "PhoneProp.qml", "BallProp.qml"]:
        comp = QQmlComponent(engine, f"nikki/assets/3d/props/{prop}")
        assert not comp.isError(), f"Error in {prop}: {[e.toString() for e in comp.errors()]}"


def test_scenes_qml_compilation():
    from pathlib import Path

    _, engine = _get_qml_engine()
    robot_scene = "nikki/assets/3d/robot/RobotDesktopScene.qml"
    assert Path(robot_scene).is_file(), "RobotDesktopScene.qml must be present in public repo"
    optional_scenes = [
        "nikki/assets/3d/michelle/MichelleDesktopScene.qml",
        "nikki/assets/3d/clonex/ClonexDesktopScene.qml",
        "nikki/assets/3d/mira/NikkiDesktopScene.qml",
    ]
    scenes = [robot_scene] + [s for s in optional_scenes if Path(s).is_file()]
    for scene in scenes:
        comp = QQmlComponent(engine, scene)
        assert not comp.isError(), f"Error in {scene}: {[e.toString() for e in comp.errors()]}"


def test_action_intents_matching():
    assert command_intents._SIT_CHAIR_RE.search("sit down") is not None
    assert command_intents._SIT_CHAIR_RE.search("take a seat") is not None
    assert command_intents._SIT_CHAIR_RE.search("sit on your chair") is not None

    assert command_intents._STAND_UP_RE.search("stand up") is not None
    assert command_intents._STAND_UP_RE.search("stand") is not None

    assert command_intents._PHONE_RE.search("check your phone") is not None
    assert command_intents._PHONE_RE.search("phone") is not None

    assert command_intents._BALL_RE.search("play with your ball") is not None
    assert command_intents._BALL_RE.search("play ball") is not None


def test_avatar_driver_props():
    from nikki.avatar.avatar_3d import AvatarDriver
    driver = AvatarDriver("michelle")

    frame_phone = driver.frame(
        action="phone",
        status="idle",
        facing=1,
        tilt=0.0,
        hop=0.0,
        voice_live=False,
        mouth_open=False,
        playing="idle",
    )
    assert frame_phone.get("hasPhone") is True
    assert frame_phone.get("propPhone") is True
    assert frame_phone.get("hasBall") is False
    assert frame_phone.get("hasChair") is False

    frame_ball = driver.frame(
        action="ball",
        status="idle",
        facing=1,
        tilt=0.0,
        hop=0.0,
        voice_live=False,
        mouth_open=False,
        playing="idle",
    )
    assert frame_ball.get("hasBall") is True
    assert frame_ball.get("propBall") is True
    assert frame_ball.get("hasPhone") is False
    assert driver._sent.get("hasChair") is False

    frame_chair = driver.frame(
        action="sit",
        status="idle",
        facing=1,
        tilt=0.0,
        hop=0.0,
        voice_live=False,
        mouth_open=False,
        playing="sit",
    )
    assert frame_chair.get("hasChair") is True
    assert frame_chair.get("propChair") is True
    assert driver._sent.get("hasChair") is True
    assert driver._sent.get("hasPhone") is False
    assert driver._sent.get("hasBall") is False

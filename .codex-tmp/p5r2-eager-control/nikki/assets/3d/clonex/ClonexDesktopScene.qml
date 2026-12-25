import QtQuick
import QtQuick3D
import "../props"

Item {
    id: root
    width: 340
    height: 440

    property string action: "idle"
    property int facing: 1
    property real tiltAngle: 0.0
    property string avatarStatus: "idle"

    // Driven by the desktop pet (nikki/ui/bubble.py) every tick:
    property bool travelling: false  // walking/running: turn side-on toward where she's going
    property real hop: 0.0           // the happy hop, as a fraction of body height
    property real voiceLevel: 0.0    // 0-1 while her voice plays: the glow pulses with it
    property real mouthLevel: 0.0    // 0-1 audio-driven jaw aperture for lip-sync
    property bool compact: false     // the desktop pet's tight framing (see the camera)
    // Set once by Avatar3DView on a low-memory machine (core/resources.py): no MSAA.
    property bool lowPower: false
    // Seated & prop actions
    readonly property bool seated: action === "sit" || action === "sitting" || action === "SitIdle" || action === "sit_sleep"
    readonly property bool hasPhone: action === "phone"
    readonly property bool hasBall: action === "ball"
    property real compactCenterY: seated ? 0.72 : 0.99  // measured: feet just above bottom edge, lower framing when seated
    Behavior on compactCenterY { NumberAnimation { duration: 600; easing.type: Easing.InOutQuad } }
    property real compactDistance: 2.32

    // Body language, from the pet's AvatarDriver (nikki/avatar/avatar_3d.py):
    property real lookYaw: 0      // head turn, degrees (+ toward screen-right), on top of the clip
    property real lookPitch: 0    // + looks up
    property real lookRoll: 0     // head tilt
    property real talkBob: 0      // a small lift of the head with each syllable while she talks
    property int nodCount: 0      // bumped to nod once (she's listening, you paused)
    property real tempo: 1.0      // clip pace: her mood's energy
    property string mood: ""
    property real _nod: 0
    readonly property color _moodTint: ({
        "happy": "#ffe0ea", "excited": "#ffd0a0", "playful": "#cdf5c8", "silly": "#fff0a8",
        "curious": "#cfe6ff", "proud": "#ffe6a8", "grateful": "#ffd8f0", "content": "#fff6ee",
        "sleepy": "#c8b8ff", "grumpy": "#b4bccb", "nervous": "#dcd4ff", "shocked": "#ffffff",
        "thoughtful": "#cfe6ff", "empathetic": "#ffd8f0", "surprised": "#ffffff", "confused": "#dcd4ff", "neutral": "#ffffff"
    })[mood] || "#ffffff"
    // People turn their heads quickly and settle; tilts are slower.
    Behavior on lookYaw { SmoothedAnimation { velocity: 150 } }
    Behavior on lookPitch { SmoothedAnimation { velocity: 90 } }
    Behavior on lookRoll { SmoothedAnimation { velocity: 45 } }
    Behavior on talkBob { NumberAnimation { duration: 110; easing.type: Easing.OutQuad } }
    onNodCountChanged: nodAnim.restart()
    SequentialAnimation {
        id: nodAnim
        NumberAnimation { target: root; property: "_nod"; to: -11; duration: 170; easing.type: Easing.OutQuad }
        NumberAnimation { target: root; property: "_nod"; to: 3; duration: 210; easing.type: Easing.InOutQuad }
        NumberAnimation { target: root; property: "_nod"; to: 0; duration: 220; easing.type: Easing.OutQuad }
    }

    readonly property real targetYRotation: (facing >= 0 ? 1 : -1) * (travelling ? 75.0 : 25.0)

    View3D {
        anchors.fill: parent
        environment: SceneEnvironment {
            clearColor: "transparent"
            backgroundMode: SceneEnvironment.Color
            antialiasingMode: root.lowPower ? SceneEnvironment.NoAA : SceneEnvironment.MSAA
            antialiasingQuality: root.lowPower ? SceneEnvironment.Medium : SceneEnvironment.High
        }
        PerspectiveCamera {
            id: camera
            // compact: level camera, centered on her, so her feet sit on the window's bottom edge
            readonly property vector3d target: root.compact ? Qt.vector3d(0, root.compactCenterY, 0) : Qt.vector3d(0, 0.9, 0)
            position: root.compact ? Qt.vector3d(0, root.compactCenterY, root.compactDistance) : Qt.vector3d(0, 1.0, 2.3)
            eulerRotation.x: Math.atan2(target.y - position.y, position.z) * 180 / Math.PI
            clipNear: 0.05
            clipFar: 100.0
        }
        DirectionalLight {
            eulerRotation: Qt.vector3d(-25, 45, 0)
            brightness: 2.8
            color: "#ffffff"
        }
        DirectionalLight {
            eulerRotation: Qt.vector3d(25, -135, 0)
            brightness: 1.6
            color: "#e8eaf6"
        }
        // State glow (listening=blue, thinking=amber, speaking=mood glow)
        PointLight {
            position: Qt.vector3d(0, 1.4, 1.5)
            brightness: root.avatarStatus === "listening" ? 3.0 :
                        root.avatarStatus === "thinking" ? 2.5 :
                        root.avatarStatus === "speaking" ? (2.2 + root.voiceLevel * 1.6) :
                        0.8 + root.voiceLevel * 1.6
            color: root.avatarStatus === "listening" ? "#64b5f6" :
                   root.avatarStatus === "thinking" ? "#ffd54f" :
                   (root.avatarStatus === "speaking" || root.voiceLevel > 0.05) ? root._moodTint : root._moodTint

            Behavior on brightness {
                NumberAnimation { duration: 300 }
            }
            Behavior on color {
                ColorAnimation { duration: 300 }
            }
        }

        // Natural idle breathing and weight shifting (removes robotic stiffness)
        property real _breathY: 0
        property real _breathRoll: 0
        SequentialAnimation on _breathY {
            loops: Animation.Infinite
            running: !root.travelling
            NumberAnimation { to: 0.007; duration: 2200; easing.type: Easing.InOutSine }
            NumberAnimation { to: -0.005; duration: 2400; easing.type: Easing.InOutSine }
        }
        SequentialAnimation on _breathRoll {
            loops: Animation.Infinite
            running: !root.travelling
            NumberAnimation { to: 0.6; duration: 3200; easing.type: Easing.InOutSine }
            NumberAnimation { to: -0.6; duration: 3400; easing.type: Easing.InOutSine }
        }

        // 3D Chair for sitting action
        Chair {
            active: root.seated
            chairScale: 0.95
            position: Qt.vector3d(0, 0, 0)
        }

        // 3D Phone Prop
        PhoneProp {
            active: root.hasPhone
            phoneScale: 1.0
            position: Qt.vector3d(0.18, 0.85, 0.35)
        }

        // 3D Play Ball Prop
        BallProp {
            active: root.hasBall
            ballScale: 1.0
            position: Qt.vector3d(0.35, 0, 0.20)
        }

        Node {
            id: characterRoot
            y: (root.hop * 1.8) + (root.seated ? -0.28 : root._breathY)
            eulerRotation: Qt.vector3d(0, root.targetYRotation, root.tiltAngle + (root.seated ? 0 : root._breathRoll))

            Behavior on y {
                NumberAnimation { duration: 400; easing.type: Easing.OutCubic }
            }
            Behavior on eulerRotation {
                Vector3dAnimation { duration: 250; easing.type: Easing.OutCubic }
            }

            ClonexBlend {
                id: character
                lookYaw: root.lookYaw
                lookPitch: root.lookPitch + root.talkBob + root._nod
                lookRoll: root.lookRoll
                tempo: root.tempo
                mouthLevel: root.mouthLevel > 0 ? root.mouthLevel : (root.voiceLevel > 0.26 ? (root.voiceLevel - 0.25) / 0.75 : 0.0)
                onCurrentActionChanged: {
                    if (root.action !== currentAction) {
                        root.action = currentAction;
                    }
                }
            }
        }
    }

    // A Binding element, not `currentAction: root.action`: the model assigns
    // currentAction itself when a one-shot finishes, which would destroy a
    // plain property binding and leave every later action ignored.
    Binding { target: character; property: "currentAction"; value: root.action }
}

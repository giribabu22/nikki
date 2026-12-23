import QtQuick
import QtQuick3D
import "../props"

Item {
    id: root
    width: 340
    height: 420

    property string action: "Idle"
    property int facing: 1
    property real tiltAngle: 0.0
    property string avatarStatus: "idle"
    property color mainColor: "#ff8da1"
    property color accentColor: "#fff0f5"

    property bool travelling: false
    property real hop: 0.0
    property real voiceLevel: 0.0
    property real mouthLevel: 0.0
    property bool compact: false
    property bool lowPower: false
    property bool propChair: false
    property bool propPhone: false
    property bool propBall: false
    readonly property bool seated: propChair || action === "Sitting" || action === "sit" || action === "sitting" || action === "sleepy" || action === "dead"
    readonly property bool hasPhone: propPhone || action === "phone"
    readonly property bool hasBall: propBall || action === "ball"
    property real compactCenterY: seated ? 2.25 : 3.10
    Behavior on compactCenterY { NumberAnimation { duration: 600; easing.type: Easing.InOutQuad } }
    property real compactDistance: 8.52

    property real lookYaw: 0
    property real lookPitch: 0
    property real lookRoll: 0
    property real talkBob: 0
    property int nodCount: 0
    property real tempo: 1.0
    property string mood: ""
    property real expressionAngry: 0.0
    property real expressionSurprised: 0.0
    property real expressionSad: 0.0
    property real _nod: 0
    readonly property color _moodTint: ({
        "happy": "#ffe0ea", "excited": "#ffd0a0", "playful": "#cdf5c8", "silly": "#fff0a8",
        "curious": "#cfe6ff", "proud": "#ffe6a8", "grateful": "#ffd8f0", "content": "#fff6ee",
        "sleepy": "#c8b8ff", "grumpy": "#b4bccb", "nervous": "#dcd4ff", "shocked": "#ffffff",
        "thoughtful": "#cfe6ff", "empathetic": "#ffd8f0", "surprised": "#ffffff", "confused": "#dcd4ff", "neutral": "#ffffff"
    })[mood] || "#ffb6c1"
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

    readonly property real targetYRotation: (facing >= 0 ? 1 : -1) * (travelling ? 75.0 : 30.0)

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
            readonly property vector3d target: root.compact ? Qt.vector3d(0, root.compactCenterY, 0) : Qt.vector3d(0, 1.6, 0)
            position: root.compact ? Qt.vector3d(0, root.compactCenterY, root.compactDistance) : Qt.vector3d(0, 3, 7.5)
            eulerRotation.x: Math.atan2(target.y - position.y, position.z) * 180 / Math.PI
            clipNear: 0.1
            clipFar: 100.0
        }
        DirectionalLight {
            eulerRotation: Qt.vector3d(-25, 45, 0)
            brightness: 2.2
            color: "#ffffff"
        }
        DirectionalLight {
            eulerRotation: Qt.vector3d(25, -135, 0)
            brightness: 1.1
            color: "#ffe0eb"
        }
        PointLight {
            position: Qt.vector3d(0, 3, 2.5)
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

        Chair {
            active: root.seated
            chairScale: 2.4
            position: Qt.vector3d(0, 0, 0)
        }

        PhoneProp {
            active: root.hasPhone
            phoneScale: 2.3
            position: Qt.vector3d(0.45, 2.3, 0.8)
        }

        BallProp {
            active: root.hasBall
            ballScale: 2.2
            position: Qt.vector3d(0.85, 0, 0.45)
        }

        Node {
            id: characterRoot
            y: root.hop * 3.2
            eulerRotation: Qt.vector3d(0, root.targetYRotation, root.tiltAngle)

            Behavior on eulerRotation {
                Vector3dAnimation { duration: 250; easing.type: Easing.OutCubic }
            }

            RobotExpressiveBlend {
                id: robot
                lookYaw: root.lookYaw
                lookPitch: root.lookPitch + root.talkBob + root._nod
                lookRoll: root.lookRoll
                tempo: root.tempo
                currentAction: root.action
                mainColor: root.mainColor
                accentColor: root.accentColor
                expressionAngry: root.expressionAngry
                expressionSurprised: root.expressionSurprised
                expressionSad: root.expressionSad
                mouthLevel: root.mouthLevel > 0 ? root.mouthLevel : (root.voiceLevel > 0.26 ? (root.voiceLevel - 0.25) / 0.75 : 0.0)
            }
        }
    }
}

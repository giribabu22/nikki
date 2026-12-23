import QtQuick
import QtQuick3D

Item {
    id: root
    width: 300
    height: 300

    property string avatarStatus: "idle"
    property int facing: 1
    property real tiltAngle: 0.0
    property string mood: "happy"
    property color characterColor: "#ffd6e0"

    readonly property real targetYRotation: facing >= 0 ? 35.0 : -35.0

    View3D {
        id: view3d
        anchors.fill: parent

        environment: SceneEnvironment {
            clearColor: "transparent"
            backgroundMode: SceneEnvironment.Color
        }

        PerspectiveCamera {
            id: camera
            position: Qt.vector3d(0, 0, 3.25)
            clipNear: 0.01
            clipFar: 100.0
        }

        DirectionalLight {
            id: keyLight
            eulerRotation: Qt.vector3d(-25, 35, 0)
            brightness: 1.8
            color: "#ffffff"
        }

        DirectionalLight {
            id: fillLight
            eulerRotation: Qt.vector3d(20, -145, 0)
            brightness: 0.9
            color: "#e8eaf6"
        }

        PointLight {
            id: glowLight
            position: Qt.vector3d(0, 0.5, 1.8)
            brightness: root.avatarStatus === "listening" ? 3.0 :
                        root.avatarStatus === "thinking" ? 2.5 :
                        root.avatarStatus === "speaking" ? 2.2 : 0.6
            color: root.avatarStatus === "listening" ? "#64b5f6" :
                   root.avatarStatus === "thinking" ? "#ffd54f" :
                   root.mood === "happy" ? "#ffb6c1" :
                   root.mood === "sleepy" ? "#b39ddb" :
                   root.mood === "playful" ? "#aed581" :
                   root.mood === "curious" ? "#cfe6ff" :
                   root.mood === "excited" ? "#ffd0a0" :
                   root.mood === "grateful" ? "#ffd8f0" :
                   root.mood === "grumpy" ? "#b4bccb" :
                   root.mood === "thoughtful" ? "#cfe6ff" :
                   root.mood === "empathetic" ? "#ffd8f0" : "#ffd6e0"

            Behavior on brightness {
                NumberAnimation { duration: 400; easing.type: Easing.OutQuad }
            }
            Behavior on color {
                ColorAnimation { duration: 400 }
            }
        }

        Node {
            id: characterRoot
            eulerRotation: Qt.vector3d(0, root.targetYRotation, root.tiltAngle)

            Behavior on eulerRotation {
                Vector3dAnimation { duration: 250; easing.type: Easing.OutCubic }
            }

            SequentialAnimation on y {
                running: true
                loops: Animation.Infinite
                NumberAnimation {
                    to: 0.04
                    duration: root.avatarStatus === "listening" ? 900 : 1600
                    easing.type: Easing.InOutSine
                }
                NumberAnimation {
                    to: -0.04
                    duration: root.avatarStatus === "listening" ? 900 : 1600
                    easing.type: Easing.InOutSine
                }
            }

            Nikki_model {
                id: nikkiMesh
                baseColor: root.characterColor
                emissiveFactor: root.avatarStatus === "listening" ? Qt.vector3d(0.1, 0.2, 0.4) :
                                root.avatarStatus === "thinking" ? Qt.vector3d(0.3, 0.2, 0.0) :
                                root.avatarStatus === "speaking" ? Qt.vector3d(0.2, 0.15, 0.25) : Qt.vector3d(0, 0, 0)
            }
        }
    }

    function triggerBounce() {
        bounceAnim.restart();
    }

    SequentialAnimation {
        id: bounceAnim
        NumberAnimation {
            target: characterRoot
            property: "y"
            to: 0.2
            duration: 180
            easing.type: Easing.OutQuad
        }
        NumberAnimation {
            target: characterRoot
            property: "y"
            to: 0.0
            duration: 220
            easing.type: Easing.OutBounce
        }
    }
}

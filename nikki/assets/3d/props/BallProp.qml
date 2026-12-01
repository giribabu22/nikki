import QtQuick
import QtQuick3D

Node {
    id: ballRoot

    property bool active: false
    property real ballScale: 1.0

    property real _appearScale: active ? 1.0 : 0.1
    opacity: active ? 1.0 : 0.0
    visible: opacity > 0.01

    Behavior on opacity {
        NumberAnimation { duration: 350; easing.type: Easing.OutCubic }
    }
    Behavior on _appearScale {
        NumberAnimation { duration: 400; easing.type: Easing.OutBack }
    }

    scale: Qt.vector3d(ballScale * _appearScale, ballScale * _appearScale, ballScale * _appearScale)

    // Ball bounce physics simulation
    property real bounceHeight: 0.08
    SequentialAnimation on bounceHeight {
        running: ballRoot.active
        loops: Animation.Infinite
        NumberAnimation { to: 0.36; duration: 420; easing.type: Easing.OutQuad }
        NumberAnimation { to: 0.08; duration: 380; easing.type: Easing.InQuad }
    }

    // Ball rotation while bouncing
    property real spinAngle: 0
    NumberAnimation on spinAngle {
        running: ballRoot.active
        loops: Animation.Infinite
        from: 0
        to: 360
        duration: 2200
    }

    PrincipledMaterial {
        id: ballMaterial
        baseColor: "#ff4757"
        roughness: 0.3
        metalness: 0.15
    }

    PrincipledMaterial {
        id: stripeMaterial
        baseColor: "#ffffff"
        roughness: 0.4
        metalness: 0.1
    }

    Node {
        y: ballRoot.bounceHeight
        eulerRotation: Qt.vector3d(25, ballRoot.spinAngle, 15)

        // Main sphere
        Model {
            source: "#Sphere"
            scale: Qt.vector3d(0.0014, 0.0014, 0.0014)
            materials: [ ballMaterial ]
        }

        // Sport stripe ring
        Model {
            source: "#Cylinder"
            scale: Qt.vector3d(0.00142, 0.0002, 0.00142)
            materials: [ stripeMaterial ]
        }
    }
}

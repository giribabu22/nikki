import QtQuick
import QtQuick3D

Node {
    id: phoneRoot

    property bool active: false
    property real phoneScale: 1.0

    property real _appearScale: active ? 1.0 : 0.2
    opacity: active ? 1.0 : 0.0
    visible: opacity > 0.01

    Behavior on opacity {
        NumberAnimation { duration: 350; easing.type: Easing.OutCubic }
    }
    Behavior on _appearScale {
        NumberAnimation { duration: 400; easing.type: Easing.OutBack }
    }

    scale: Qt.vector3d(phoneScale * _appearScale, phoneScale * _appearScale, phoneScale * _appearScale)

    // Gentle float / breath animation
    property real _bob: 0
    SequentialAnimation on _bob {
        running: phoneRoot.active
        loops: Animation.Infinite
        NumberAnimation { to: 0.02; duration: 1400; easing.type: Easing.InOutSine }
        NumberAnimation { to: -0.02; duration: 1400; easing.type: Easing.InOutSine }
    }

    // Phone materials
    PrincipledMaterial {
        id: phoneBodyMaterial
        baseColor: "#1e272e"
        metalness: 0.85
        roughness: 0.35
    }

    PrincipledMaterial {
        id: screenMaterial
        baseColor: "#38bdf8"
        roughness: 0.15
        emissiveFactor: Qt.vector3d(0.6, 0.75, 0.95)
    }

    PrincipledMaterial {
        id: cameraLensMaterial
        baseColor: "#000000"
        roughness: 0.1
        metalness: 0.9
    }

    Node {
        y: phoneRoot._bob
        eulerRotation: Qt.vector3d(-15, 20, 10)

        // Body chassis
        Model {
            source: "#Cube"
            scale: Qt.vector3d(0.0008, 0.00155, 0.00009)
            materials: [ phoneBodyMaterial ]
        }

        // Screen glass
        Model {
            source: "#Cube"
            scale: Qt.vector3d(0.00074, 0.00146, 0.00002)
            position: Qt.vector3d(0, 0, 0.004)
            materials: [ screenMaterial ]
        }

        // Camera notch / bump on back
        Model {
            source: "#Cylinder"
            scale: Qt.vector3d(0.00012, 0.00003, 0.00012)
            position: Qt.vector3d(0.022, 0.052, -0.005)
            materials: [ cameraLensMaterial ]
        }
    }
}

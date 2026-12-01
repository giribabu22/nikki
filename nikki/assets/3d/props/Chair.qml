import QtQuick
import QtQuick3D

Node {
    id: chairRoot

    property bool active: false
    property real chairScale: 1.0
    property real seatHeight: 0.44
    property color cushionColor: "#263238"
    property color frameColor: "#90a4ae"
    property color woodAccent: "#5d4037"

    property real _appearScale: active ? 1.0 : 0.4
    opacity: active ? 1.0 : 0.0
    visible: opacity > 0.01

    Behavior on opacity {
        NumberAnimation { duration: 400; easing.type: Easing.OutCubic }
    }
    Behavior on _appearScale {
        NumberAnimation { duration: 450; easing.type: Easing.OutBack }
    }

    scale: Qt.vector3d(chairScale * _appearScale, chairScale * _appearScale, chairScale * _appearScale)

    // Materials
    PrincipledMaterial {
        id: cushionMaterial
        baseColor: chairRoot.cushionColor
        roughness: 0.75
        metalness: 0.1
    }

    PrincipledMaterial {
        id: frameMaterial
        baseColor: chairRoot.frameColor
        roughness: 0.3
        metalness: 0.85
    }

    PrincipledMaterial {
        id: woodMaterial
        baseColor: chairRoot.woodAccent
        roughness: 0.55
        metalness: 0.05
    }

    // Seat cushion
    Model {
        id: cushion
        source: "#Cube"
        scale: Qt.vector3d(0.0048, 0.0008, 0.0046)
        position: Qt.vector3d(0, chairRoot.seatHeight, 0)
        materials: [ cushionMaterial ]
    }

    // Backrest
    Model {
        id: backrest
        source: "#Cube"
        scale: Qt.vector3d(0.0044, 0.0036, 0.0006)
        position: Qt.vector3d(0, chairRoot.seatHeight + 0.24, -0.20)
        eulerRotation.x: -8
        materials: [ woodMaterial ]
    }

    // Backrest supports
    Model {
        source: "#Cylinder"
        scale: Qt.vector3d(0.0002, 0.0026, 0.0002)
        position: Qt.vector3d(-0.16, chairRoot.seatHeight + 0.12, -0.19)
        materials: [ frameMaterial ]
    }
    Model {
        source: "#Cylinder"
        scale: Qt.vector3d(0.0002, 0.0026, 0.0002)
        position: Qt.vector3d(0.16, chairRoot.seatHeight + 0.12, -0.19)
        materials: [ frameMaterial ]
    }

    // 4 Splayed Legs
    // Front Left
    Model {
        source: "#Cylinder"
        scale: Qt.vector3d(0.00028, chairRoot.seatHeight * 1.02 * 0.01, 0.00028)
        position: Qt.vector3d(-0.19, chairRoot.seatHeight * 0.49, 0.17)
        eulerRotation: Qt.vector3d(4, 0, 4)
        materials: [ frameMaterial ]
    }
    // Front Right
    Model {
        source: "#Cylinder"
        scale: Qt.vector3d(0.00028, chairRoot.seatHeight * 1.02 * 0.01, 0.00028)
        position: Qt.vector3d(0.19, chairRoot.seatHeight * 0.49, 0.17)
        eulerRotation: Qt.vector3d(4, 0, -4)
        materials: [ frameMaterial ]
    }
    // Back Left
    Model {
        source: "#Cylinder"
        scale: Qt.vector3d(0.00028, chairRoot.seatHeight * 1.02 * 0.01, 0.00028)
        position: Qt.vector3d(-0.19, chairRoot.seatHeight * 0.49, -0.17)
        eulerRotation: Qt.vector3d(-4, 0, 4)
        materials: [ frameMaterial ]
    }
    // Back Right
    Model {
        source: "#Cylinder"
        scale: Qt.vector3d(0.00028, chairRoot.seatHeight * 1.02 * 0.01, 0.00028)
        position: Qt.vector3d(0.19, chairRoot.seatHeight * 0.49, -0.17)
        eulerRotation: Qt.vector3d(-4, 0, -4)
        materials: [ frameMaterial ]
    }
}

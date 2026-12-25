import QtQuick
import QtQuick3D

Node {
    id: node

    property color baseColor: "#ffd6e0"
    property real roughness: 0.35
    property real metalness: 0.05
    property vector3d emissiveFactor: Qt.vector3d(0, 0, 0)

    // Resources
    PrincipledMaterial {
        id: principledMaterial
        baseColor: node.baseColor
        metalness: node.metalness
        roughness: node.roughness
        emissiveFactor: node.emissiveFactor
        alphaMode: PrincipledMaterial.Opaque
    }

    // Nodes:
    Node {
        id: world
        objectName: "world"
        Model {
            id: geometry_0
            objectName: "geometry_0"
            source: "meshes/geometry_0_mesh.mesh"
            materials: [
                principledMaterial
            ]
        }
    }
}

import QtQuick
import QtQuick3D

import QtQuick.Timeline
import QtQuick.Timeline.BlendTrees

Node {
    id: node
    property string currentAction: "idle"

    // Resources
    property url textureData: "maps/textureData.png"
    property url textureData8: "maps/textureData8.png"
    property url textureData10: "maps/textureData10.png"
    Texture {
        id: _0_texture
        generateMipmaps: true
        mipFilter: Texture.Linear
        source: node.textureData
    }
    Texture {
        id: _1_texture
        generateMipmaps: true
        mipFilter: Texture.Linear
        source: node.textureData8
    }
    Texture {
        id: _2_texture
        generateMipmaps: true
        mipFilter: Texture.Linear
        source: node.textureData10
    }
    PrincipledMaterial {
        id: ch03_Body_material
        objectName: "Ch03_Body"
        baseColorMap: _0_texture
        metalnessMap: _1_texture
        roughnessMap: _1_texture
        metalness: 0.0
        roughness: 0.65
        normalMap: _2_texture
        cullMode: PrincipledMaterial.NoCulling
        alphaMode: PrincipledMaterial.Opaque
        indexOfRefraction: 1.4500000476837158
    }
    Skin {
        id: skin
        joints: [
            mixamorig_Hips,
            mixamorig_Spine,
            mixamorig_Spine1,
            mixamorig_Spine2,
            mixamorig_Neck,
            mixamorig_Head,
            mixamorig_HeadTop_End,
            mixamorig_LeftShoulder,
            mixamorig_LeftArm,
            mixamorig_LeftForeArm,
            mixamorig_LeftHand,
            mixamorig_LeftHandThumb1,
            mixamorig_LeftHandThumb2,
            mixamorig_LeftHandThumb3,
            mixamorig_LeftHandThumb4,
            mixamorig_LeftHandIndex1,
            mixamorig_LeftHandIndex2,
            mixamorig_LeftHandIndex3,
            mixamorig_LeftHandIndex4,
            mixamorig_LeftHandMiddle1,
            mixamorig_LeftHandMiddle2,
            mixamorig_LeftHandMiddle3,
            mixamorig_LeftHandMiddle4,
            mixamorig_LeftHandRing1,
            mixamorig_LeftHandRing2,
            mixamorig_LeftHandRing3,
            mixamorig_LeftHandRing4,
            mixamorig_LeftHandPinky1,
            mixamorig_LeftHandPinky2,
            mixamorig_LeftHandPinky3,
            mixamorig_LeftHandPinky4,
            mixamorig_RightShoulder,
            mixamorig_RightArm,
            mixamorig_RightForeArm,
            mixamorig_RightHand,
            mixamorig_RightHandThumb1,
            mixamorig_RightHandThumb2,
            mixamorig_RightHandThumb3,
            mixamorig_RightHandThumb4,
            mixamorig_RightHandIndex1,
            mixamorig_RightHandIndex2,
            mixamorig_RightHandIndex3,
            mixamorig_RightHandIndex4,
            mixamorig_RightHandMiddle1,
            mixamorig_RightHandMiddle2,
            mixamorig_RightHandMiddle3,
            mixamorig_RightHandMiddle4,
            mixamorig_RightHandRing1,
            mixamorig_RightHandRing2,
            mixamorig_RightHandRing3,
            mixamorig_RightHandRing4,
            mixamorig_RightHandPinky1,
            mixamorig_RightHandPinky2,
            mixamorig_RightHandPinky3,
            mixamorig_RightHandPinky4,
            mixamorig_LeftUpLeg,
            mixamorig_LeftLeg,
            mixamorig_LeftFoot,
            mixamorig_LeftToeBase,
            mixamorig_LeftToe_End,
            mixamorig_RightUpLeg,
            mixamorig_RightLeg,
            mixamorig_RightFoot,
            mixamorig_RightToeBase,
            mixamorig_RightToe_End
        ]
        inverseBindPoses: [
            Qt.matrix4x4(100, 0, 0, 0, 0, 100, 1.62921e-05, -102.625, 0, -1.62921e-05, 100, 0.521241, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, 0, 0, 99.9984, -0.565524, -108.272, 0, 0.565524, 99.9984, -0.0591541, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, 0, 0, 99.9984, -0.56552, -114.859, 0, 0.56552, 99.9984, -0.0591496, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, 0, 0, 99.9984, -0.565523, -122.387, 0, 0.565523, 99.9984, -0.059153, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, 0, 0, 100, 1.61989e-05, -130.854, 0, -1.62921e-05, 100, 0.680887, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, 0, 0, 100, 1.61989e-05, -136.853, 0, -1.62921e-05, 100, 1.83984, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, 0, 0, 100, 1.61989e-05, -158.602, 0, -1.62921e-05, 100, 6.04161, 0, 0, 0, 1),
            Qt.matrix4x4(-0.509221, -0.565639, -99.9971, 0.0593027, 94.9903, -31.2529, -0.30693, 37.2982, -31.2502, -94.9892, 0.69645, 124.3, 0, 0, 0, 1),
            Qt.matrix4x4(1.04634, -1.07735, -99.9887, 0.552343, 99.979, -1.75217, 1.06513, -8.00071, -1.76345, -99.9789, 1.05879, 127.643, 0, 0, 0, 1),
            Qt.matrix4x4(3.10048, -1.11311, -99.9457, -0.109519, 99.9519, -0.0105282, 3.1008, -34.3986, -0.0450382, -99.9938, 1.11226, 127.07, 0, 0, 0, 1),
            Qt.matrix4x4(-2.78972, 11.1156, -99.3411, -12.3479, 99.9025, 3.7113, -2.3902, -60.6831, 3.42116, -99.311, -11.2083, 124.287, 0, 0, 0, 1),
            Qt.matrix4x4(55.0455, 11.2329, -82.7274, -44.3832, 79.3015, -38.0147, 47.6042, 0.617172, -26.1012, -91.808, -29.8332, 131.334, 0, 0, 0, 1),
            Qt.matrix4x4(55.0454, 11.2329, -82.7274, -43.941, 80.7466, -32.3413, 49.336, -9.9142, -21.2132, -93.9567, -26.8726, 130.973, 0, 0, 0, 1),
            Qt.matrix4x4(55.0454, 11.2329, -82.7274, -43.9911, 81.522, -28.6022, 50.3596, -18.1865, -18.005, -95.1616, -24.9015, 130.356, 0, 0, 0, 1),
            Qt.matrix4x4(55.0453, 11.2329, -82.7275, -44.383, 81.522, -28.6021, 50.3595, -20.8636, -18.005, -95.1617, -24.9014, 130.356, 0, 0, 0, 1),
            Qt.matrix4x4(8.18407, 11.4556, -99.004, -17.1621, 99.6637, -0.522338, 8.17817, -62.529, 0.419723, -99.3403, -11.4598, 126.179, 0, 0, 0, 1),
            Qt.matrix4x4(8.18411, 11.4556, -99.004, -17.1616, 99.6572, -2.14483, 7.98994, -63.4595, -1.20817, -99.3185, -11.5919, 127.232, 0, 0, 0, 1),
            Qt.matrix4x4(8.18411, 11.4556, -99.004, -17.162, 99.6635, -1.39557, 8.07715, -67.1659, -0.456387, -99.3319, -11.5313, 126.729, 0, 0, 0, 1),
            Qt.matrix4x4(8.1841, 11.4556, -99.004, -17.1621, 99.6635, -1.39558, 8.07715, -69.5003, -0.456392, -99.3319, -11.5313, 126.729, 0, 0, 0, 1),
            Qt.matrix4x4(-0.67023, 11.1919, -99.3695, -12.9641, 99.8977, 4.5191, -0.1648, -69.1107, 4.47216, -99.2689, -11.2107, 123.671, 0, 0, 0, 1),
            Qt.matrix4x4(-0.670229, 11.1918, -99.3695, -12.9621, 99.8211, -5.82953, -1.32983, -59.2351, -5.94161, -99.2006, -11.1327, 130.54, 0, 0, 0, 1),
            Qt.matrix4x4(-0.670218, 11.1919, -99.3695, -12.9677, 99.6672, 8.1485, 0.245541, -80.1263, 8.1246, -99.0371, -11.2092, 120.488, 0, 0, 0, 1),
            Qt.matrix4x4(-0.670218, 11.1919, -99.3695, -12.9641, 99.6672, 8.1485, 0.245541, -82.8783, 8.1246, -99.0371, -11.2092, 120.488, 0, 0, 0, 1),
            Qt.matrix4x4(-7.60834, 10.9235, -99.11, -9.92759, 99.1673, 11.1868, -6.37976, -77.307, 10.3904, -98.7701, -11.6837, 119.07, 0, 0, 0, 1),
            Qt.matrix4x4(-7.60835, 10.9236, -99.11, -9.92332, 99.6797, 3.29114, -7.28933, -70.4223, 2.46559, -99.3471, -11.139, 125.07, 0, 0, 0, 1),
            Qt.matrix4x4(-7.60834, 10.9235, -99.11, -9.92401, 99.6584, -2.36838, -7.91146, -65.8666, -3.21151, -99.3734, -10.706, 129.028, 0, 0, 0, 1),
            Qt.matrix4x4(-7.60834, 10.9235, -99.11, -9.92756, 99.6584, -2.36839, -7.91146, -68.1473, -3.21152, -99.3734, -10.706, 129.028, 0, 0, 0, 1),
            Qt.matrix4x4(-10.3434, 10.8029, -98.8752, -9.65331, 99.4398, 3.30034, -10.0418, -67.4148, 2.17841, -99.36, -11.0837, 125.11, 0, 0, 0, 1),
            Qt.matrix4x4(-10.3434, 10.8028, -98.8753, -9.65381, 99.4637, 1.11406, -10.2832, -67.1262, -0.00935006, -99.4085, -10.8601, 126.618, 0, 0, 0, 1),
            Qt.matrix4x4(-10.3434, 10.8029, -98.8752, -9.65524, 99.129, 9.26767, -9.35734, -79.2344, 8.15257, -98.9818, -11.6674, 120.522, 0, 0, 0, 1),
            Qt.matrix4x4(-10.3434, 10.8029, -98.8752, -9.65333, 99.129, 9.26767, -9.35734, -80.894, 8.15257, -98.9818, -11.6674, 120.522, 0, 0, 0, 1),
            Qt.matrix4x4(0.137003, 0.565658, 99.9983, -0.05932, -94.9904, -31.2527, 0.306951, 37.3022, 31.2539, -94.9892, 0.494502, 124.299, 0, 0, 0, 1),
            Qt.matrix4x4(0.642943, 0.732101, 99.9953, -0.219695, -99.9825, -1.75248, 0.655713, -8.00402, 1.7572, -99.982, 0.720711, 127.643, 0, 0, 0, 1),
            Qt.matrix4x4(3.18078, 0.776342, 99.9464, 0.597953, -99.9494, -0.010664, 3.18098, -34.3961, 0.0353595, -99.997, 0.775616, 127.069, 0, 0, 0, 1),
            Qt.matrix4x4(-2.9777, -10.0816, 99.446, 10.944, -99.8801, 4.16911, -2.56803, -61.2521, -3.88711, -99.4032, -10.1936, 124.139, 0, 0, 0, 1),
            Qt.matrix4x4(54.8909, -10.6484, 82.9072, 43.5716, -79.1424, -38.5372, 47.4487, 1.31442, 26.8976, -91.6597, -29.5808, 131.587, 0, 0, 0, 1),
            Qt.matrix4x4(54.8908, -10.6485, 82.9072, 43.1336, -80.9201, -31.6298, 49.5127, -11.0168, 20.951, -94.2665, -25.9786, 131.131, 0, 0, 0, 1),
            Qt.matrix4x4(54.8909, -10.6484, 82.9072, 43.1856, -81.2949, -29.8748, 49.9864, -16.5075, 19.4456, -94.8373, -25.0552, 130.847, 0, 0, 0, 1),
            Qt.matrix4x4(54.8909, -10.6484, 82.9072, 43.5716, -81.2949, -29.8748, 49.9864, -19.1327, 19.4456, -94.8373, -25.0552, 130.847, 0, 0, 0, 1),
            Qt.matrix4x4(9.77927, -10.5308, 98.962, 17.0229, -99.5196, -0.577126, 9.77299, -62.4156, -0.458032, -99.4423, -10.5367, 126.325, 0, 0, 0, 1),
            Qt.matrix4x4(9.77927, -10.5308, 98.962, 17.0238, -99.4547, -4.65539, 9.33259, -60.1285, 3.62428, -99.335, -10.9286, 128.9, 0, 0, 0, 1),
            Qt.matrix4x4(9.7793, -10.5308, 98.962, 17.0295, -99.1815, 7.17185, 10.5642, -77.7895, -8.20989, -99.185, -9.74327, 120.516, 0, 0, 0, 1),
            Qt.matrix4x4(9.7793, -10.5308, 98.962, 17.0229, -99.1815, 7.17183, 10.5642, -80.1531, -8.20987, -99.185, -9.74328, 120.516, 0, 0, 0, 1),
            Qt.matrix4x4(0.424678, -10.2176, 99.4757, 12.4348, -99.9584, 2.79568, 0.713919, -66.843, -2.85396, -99.4374, -10.2015, 124.947, 0, 0, 0, 1),
            Qt.matrix4x4(0.42467, -10.2176, 99.4757, 12.4255, -99.9262, -3.84198, 0.0319871, -61.6653, 3.81857, -99.4024, -10.2264, 129.347, 0, 0, 0, 1),
            Qt.matrix4x4(0.424674, -10.2177, 99.4757, 12.4256, -99.2718, -12.0187, -0.810676, -53.9771, 12.0385, -98.7479, -10.1943, 134.251, 0, 0, 0, 1),
            Qt.matrix4x4(0.424674, -10.2177, 99.4757, 12.4348, -99.2718, -12.0187, -0.810676, -56.6686, 12.0385, -98.7479, -10.1943, 134.251, 0, 0, 0, 1),
            Qt.matrix4x4(-4.81753, -10.0031, 99.3818, 10.6607, -99.7359, 5.89614, -4.24121, -70.8713, -5.43542, -99.3236, -10.2607, 123.073, 0, 0, 0, 1),
            Qt.matrix4x4(-4.81754, -10.0031, 99.3818, 10.6592, -99.7955, 4.66658, -4.36787, -72.1582, -4.2008, -99.3889, -10.2074, 123.975, 0, 0, 0, 1),
            Qt.matrix4x4(-4.81753, -10.0031, 99.3818, 10.6593, -99.8434, 3.31415, -4.50631, -73.2005, -2.84288, -99.4432, -10.1471, 124.983, 0, 0, 0, 1),
            Qt.matrix4x4(-4.81753, -10.0031, 99.3818, 10.6607, -99.8434, 3.31414, -4.50631, -75.5536, -2.84287, -99.4432, -10.1471, 124.983, 0, 0, 0, 1),
            Qt.matrix4x4(-10.9007, -9.71868, 98.9279, 7.86405, -99.2196, 7.12533, -10.2328, -72.2295, -6.05444, -99.2712, -10.4195, 122.5, 0, 0, 0, 1),
            Qt.matrix4x4(-10.9007, -9.71869, 98.9279, 7.86475, -99.4015, 0.349258, -10.9186, -66.1642, 0.715638, -99.526, -9.6986, 127.301, 0, 0, 0, 1),
            Qt.matrix4x4(-10.9007, -9.71867, 98.9279, 7.87112, -98.0871, 17.1981, -9.11854, -88.7036, -16.1275, -98.0295, -11.4075, 113.925, 0, 0, 0, 1),
            Qt.matrix4x4(-10.9007, -9.71867, 98.9279, 7.86402, -98.0871, 17.198, -9.11855, -90.3156, -16.1274, -98.0295, -11.4075, 113.925, 0, 0, 0, 1),
            Qt.matrix4x4(-99.7834, -6.56965, 0.102188, 12.7697, 6.57044, -99.7718, 1.55566, 93.1744, -2.06625e-05, 1.55902, 99.9878, -0.494205, 0, 0, 0, 1),
            Qt.matrix4x4(-99.9718, -2.35434, 0.0366667, 10.7258, 2.3546, -99.948, 2.20274, 57.488, -0.0149858, 2.203, 99.9757, -0.952959, 0, 0, 0, 1),
            Qt.matrix4x4(-99.8467, -2.46128, -4.94855, 10.76, -2.26692, -63.4173, 77.2859, 6.98322, -5.04031, 77.28, 63.2645, -8.79816, 0, 0, 0, 1),
            Qt.matrix4x4(-99.9722, 1.88296, -1.38757, 10.2489, -1.42037, -1.75221, 99.9745, -13.186, 1.85814, 99.9669, 1.77848, -1.53664, 0, 0, 0, 1),
            Qt.matrix4x4(-99.9722, 1.88293, -1.38757, 10.2489, -1.42036, -1.75222, 99.9745, -19.851, 1.85811, 99.9669, 1.77849, -1.53664, 0, 0, 0, 1),
            Qt.matrix4x4(-99.7834, 6.57091, -0.0467458, -12.7704, -6.57108, -99.7813, 0.712026, 93.1752, 3.78682e-05, 0.713562, 99.9975, 0.299004, 0, 0, 0, 1),
            Qt.matrix4x4(-99.9718, 2.35501, -0.0168263, -10.7261, -2.35509, -99.969, 0.804498, 57.4949, 0.00201969, 0.804674, 99.9968, -0.24957, 0, 0, 0, 1),
            Qt.matrix4x4(-99.8624, 2.39007, 4.65728, -10.7261, 2.20052, -61.5573, 78.7772, 7.18078, 4.74966, 78.7717, 61.4203, -8.65282, 0, 0, 0, 1),
            Qt.matrix4x4(-99.9737, -1.79969, 1.3865, -10.2511, 1.4179, -1.75012, 99.9746, -13.2759, -1.77493, 99.9685, 1.77519, -1.52928, 0, 0, 0, 1),
            Qt.matrix4x4(-99.9737, -1.79969, 1.38648, -10.2511, 1.41787, -1.75013, 99.9746, -19.9535, -1.77493, 99.9685, 1.7752, -1.52928, 0, 0, 0, 1)
        ]
    }

    // Nodes:
    Node {
        id: character
        objectName: "Character"
        rotation: Qt.quaternion(0.707107, 0.707107, 0, 0)
        scale: Qt.vector3d(0.01, 0.01, 0.01)
        Model {
            id: ch03
            objectName: "Ch03"
            source: "meshes/mesh_mesh.mesh"
            skin: skin
            materials: [
                ch03_Body_material
            ]
        }
        Node {
            id: mixamorig_Hips
            objectName: "mixamorig:Hips"
            position: Qt.vector3d(0, -0.521241, -102.625)
            rotation: Qt.quaternion(0.707107, -0.707107, 0, 0)
            scale: Qt.vector3d(1, 1, 1)
            Node {
                id: mixamorig_Spine
                objectName: "mixamorig:Spine"
                position: Qt.vector3d(0, 5.64573, -0.0319295)
                rotation: Qt.quaternion(0.999996, -0.00282771, 0, 0)
                scale: Qt.vector3d(1, 1, 1)
                Node {  // posture pivot (spine) (scripts/blend_3d_models.py)
                    position: Qt.vector3d(0, 6.58679, -2.98023e-08)
                    rotation: node._posture_spine
                    Node {
                        position: Qt.vector3d(-0, -6.58679, 2.98023e-08)
                        Node {
                            id: mixamorig_Spine1
                            objectName: "mixamorig:Spine1"
                            position: Qt.vector3d(0, 6.58679, -2.98023e-08)
                            rotation: Qt.quaternion(1, 1.95578e-08, 0, 0)
                            Node {
                                id: mixamorig_Spine2
                                objectName: "mixamorig:Spine2"
                                position: Qt.vector3d(0, 7.52773, -4.84288e-08)
                                rotation: Qt.quaternion(1, -1.39698e-08, 0, 0)
                                Node {
                                    id: mixamorig_Neck
                                    objectName: "mixamorig:Neck"
                                    position: Qt.vector3d(0, 8.46874, 4.06057e-07)
                                    rotation: Qt.quaternion(0.999996, 0.00282771, 0, 0)
                                    scale: Qt.vector3d(1, 1, 1)
                                    Node {  // look pivot at the head joint (scripts/blend_3d_models.py)
                                        position: Qt.vector3d(0, 5.9989, -1.15896)
                                        rotation: node._lookRotation
                                        Node {
                                            position: Qt.vector3d(-0, -5.9989, 1.15896)
                                            Node {
                                                id: mixamorig_Head
                                                objectName: "mixamorig:Head"
                                                position: Qt.vector3d(0, 5.9989, -1.15896)
                                                rotation: Qt.quaternion(1, 7.10543e-15, 0, 0)
                                                scale: Qt.vector3d(1, 1, 1)
                                                Node {
                                                    id: mixamorig_HeadTop_End
                                                    objectName: "mixamorig:HeadTop_End"
                                                    position: Qt.vector3d(0, 21.7488, -4.20176)
                                                    rotation: Qt.quaternion(1, 7.10543e-15, 0, 0)
                                                    scale: Qt.vector3d(1, 1, 1)
                                                }
                                            }
                                        }
                                    }
                                }
                                Node {  // posture pivot (l_shoulder) (scripts/blend_3d_models.py)
                                    position: Qt.vector3d(3.41461, 7.34336, -0.0173984)
                                    rotation: node._posture_l_shoulder
                                    Node {
                                        position: Qt.vector3d(-3.41461, -7.34336, 0.0173984)
                                        Node {
                                            id: mixamorig_LeftShoulder
                                            objectName: "mixamorig:LeftShoulder"
                                            position: Qt.vector3d(3.41461, 7.34336, -0.0173984)
                                            rotation: Qt.quaternion(-0.41352, -0.571363, -0.41563, 0.57428)
                                            scale: Qt.vector3d(1, 1, 1)
                                            Node {  // posture pivot (l_arm) (scripts/blend_3d_models.py)
                                                position: Qt.vector3d(2.98023e-06, 7.1897, -8.01068e-05)
                                                rotation: node._posture_l_arm
                                                Node {
                                                    position: Qt.vector3d(-2.98023e-06, -7.1897, 8.01068e-05)
                                                    Node {
                                                        id: mixamorig_LeftArm
                                                        objectName: "mixamorig:LeftArm"
                                                        position: Qt.vector3d(2.98023e-06, 7.1897, -8.01068e-05)
                                                        rotation: Qt.quaternion(0.988722, -0.149536, -0.00122449, 0.00809586)
                                                        scale: Qt.vector3d(1, 1, 1)
                                                        Node {  // posture pivot (l_forearm) (scripts/blend_3d_models.py)
                                                            position: Qt.vector3d(-4.32134e-06, 24.2036, 7.20434e-05)
                                                            rotation: node._posture_l_forearm
                                                            Node {
                                                                position: Qt.vector3d(4.32134e-06, -24.2036, -7.20434e-05)
                                                                Node {
                                                                    id: mixamorig_LeftForeArm
                                                                    objectName: "mixamorig:LeftForeArm"
                                                                    position: Qt.vector3d(-4.32134e-06, 24.2036, 7.20434e-05)
                                                                    rotation: Qt.quaternion(0.99991, -0.0085961, -8.82558e-05, 0.0102741)
                                                                    scale: Qt.vector3d(1, 1, 1)
                                                                    Node {
                                                                        id: mixamorig_LeftHand
                                                                        objectName: "mixamorig:LeftHand"
                                                                        position: Qt.vector3d(4.45917e-05, 21.5951, 6.61928e-05)
                                                                        rotation: Qt.quaternion(0.997541, -0.017205, 0.0617326, -0.0283571)
                                                                        scale: Qt.vector3d(1, 1, 1)
                                                                        Node {
                                                                            id: mixamorig_LeftHandThumb1
                                                                            objectName: "mixamorig:LeftHandThumb1"
                                                                            position: Qt.vector3d(-2.14527, 2.09823, 1.10668)
                                                                            rotation: Qt.quaternion(0.938346, 0.170247, 0.0537111, 0.296038)
                                                                            scale: Qt.vector3d(1, 1, 1)
                                                                            Node {
                                                                                id: mixamorig_LeftHandThumb2
                                                                                objectName: "mixamorig:LeftHandThumb2"
                                                                                position: Qt.vector3d(-0.442215, 2.52024, -0.000102758)
                                                                                rotation: Qt.quaternion(0.999534, -0.0305266, -2.23622e-08, -1.78897e-07)
                                                                                scale: Qt.vector3d(1, 1, 1)
                                                                                Node {
                                                                                    id: mixamorig_LeftHandThumb3
                                                                                    objectName: "mixamorig:LeftHandThumb3"
                                                                                    position: Qt.vector3d(0.0500994, 3.10547, 4.66108e-05)
                                                                                    rotation: Qt.quaternion(0.999805, -0.0197673, -8.38354e-08, -2.33808e-07)
                                                                                    scale: Qt.vector3d(1, 1, 1)
                                                                                    Node {
                                                                                        id: mixamorig_LeftHandThumb4
                                                                                        objectName: "mixamorig:LeftHandThumb4"
                                                                                        position: Qt.vector3d(0.392127, 2.67708, 1.54972e-06)
                                                                                        rotation: Qt.quaternion(1, -1.11759e-07, -4.8615e-07, -3.93949e-07)
                                                                                        scale: Qt.vector3d(1, 1, 1)
                                                                                    }
                                                                                }
                                                                            }
                                                                        }
                                                                        Node {
                                                                            id: mixamorig_LeftHandIndex1
                                                                            objectName: "mixamorig:LeftHandIndex1"
                                                                            position: Qt.vector3d(-2.56105, 7.10006, 0.048574)
                                                                            rotation: Qt.quaternion(0.998377, 0.0150378, 0.000827354, 0.0549149)
                                                                            scale: Qt.vector3d(1, 1, 1)
                                                                            Node {
                                                                                id: mixamorig_LeftHandIndex2
                                                                                objectName: "mixamorig:LeftHandIndex2"
                                                                                position: Qt.vector3d(-0.000567913, 3.00012, -1.86265e-05)
                                                                                rotation: Qt.quaternion(0.999967, 0.00816695, 4.85395e-08, 2.25358e-07)
                                                                                Node {
                                                                                    id: mixamorig_LeftHandIndex3
                                                                                    objectName: "mixamorig:LeftHandIndex3"
                                                                                    position: Qt.vector3d(0.000474453, 2.74858, 4.29451e-05)
                                                                                    rotation: Qt.quaternion(0.999993, -0.00377173, -8.45836e-08, -4.64501e-08)
                                                                                    scale: Qt.vector3d(1, 1, 1)
                                                                                    Node {
                                                                                        id: mixamorig_LeftHandIndex4
                                                                                        objectName: "mixamorig:LeftHandIndex4"
                                                                                        position: Qt.vector3d(9.29832e-05, 2.33435, -7.7188e-06)
                                                                                        rotation: Qt.quaternion(1, 2.39816e-08, -1.90557e-08, -2.61061e-08)
                                                                                        scale: Qt.vector3d(1, 1, 1)
                                                                                    }
                                                                                }
                                                                            }
                                                                        }
                                                                        Node {
                                                                            id: mixamorig_LeftHandMiddle1
                                                                            objectName: "mixamorig:LeftHandMiddle1"
                                                                            position: Qt.vector3d(-0.824912, 7.38266, -0.104781)
                                                                            rotation: Qt.quaternion(0.99993, -0.00525891, -5.54954e-05, 0.0106051)
                                                                            scale: Qt.vector3d(1, 1, 1)
                                                                            Node {
                                                                                id: mixamorig_LeftHandMiddle2
                                                                                objectName: "mixamorig:LeftHandMiddle2"
                                                                                position: Qt.vector3d(-0.00189561, 3.37954, 4.42043e-05)
                                                                                rotation: Qt.quaternion(0.998643, 0.0520714, -3.80306e-07, 7.69385e-09)
                                                                                scale: Qt.vector3d(1, 1, 1)
                                                                                Node {
                                                                                    id: mixamorig_LeftHandMiddle3
                                                                                    objectName: "mixamorig:LeftHandMiddle3"
                                                                                    position: Qt.vector3d(0.00551161, 3.19085, 4.62309e-05)
                                                                                    rotation: Qt.quaternion(0.997523, -0.0703369, 3.0605e-07, 5.84105e-08)
                                                                                    scale: Qt.vector3d(1, 1, 1)
                                                                                    Node {
                                                                                        id: mixamorig_LeftHandMiddle4
                                                                                        objectName: "mixamorig:LeftHandMiddle4"
                                                                                        position: Qt.vector3d(-0.00362185, 2.75204, -6.83963e-06)
                                                                                        rotation: Qt.quaternion(1, -6.25732e-10, -4.2055e-09, 5.82077e-10)
                                                                                        scale: Qt.vector3d(1, 1, 1)
                                                                                    }
                                                                                }
                                                                            }
                                                                        }
                                                                        Node {
                                                                            id: mixamorig_LeftHandRing1
                                                                            objectName: "mixamorig:LeftHandRing1"
                                                                            position: Qt.vector3d(0.887789, 7.53756, 0.0963414)
                                                                            rotation: Qt.quaternion(0.999095, -0.0350213, 0.000845736, -0.0241251)
                                                                            scale: Qt.vector3d(1, 1, 1)
                                                                            Node {
                                                                                id: mixamorig_LeftHandRing2
                                                                                objectName: "mixamorig:LeftHandRing2"
                                                                                position: Qt.vector3d(-0.00429416, 2.84523, 2.9251e-05)
                                                                                rotation: Qt.quaternion(0.999207, 0.039822, 1.19537e-07, -4.31661e-08)
                                                                                scale: Qt.vector3d(1, 1, 1)
                                                                                Node {
                                                                                    id: mixamorig_LeftHandRing3
                                                                                    objectName: "mixamorig:LeftHandRing3"
                                                                                    position: Qt.vector3d(0.000745535, 2.68098, -1.06245e-05)
                                                                                    rotation: Qt.quaternion(0.999595, 0.0284682, -2.48735e-07, 5.86389e-08)
                                                                                    scale: Qt.vector3d(1, 1, 1)
                                                                                    Node {
                                                                                        id: mixamorig_LeftHandRing4
                                                                                        objectName: "mixamorig:LeftHandRing4"
                                                                                        position: Qt.vector3d(0.00354683, 2.28072, -6.4224e-06)
                                                                                        rotation: Qt.quaternion(1, 4.07454e-08, 2.241e-08, -1.16415e-09)
                                                                                        scale: Qt.vector3d(1, 1, 1)
                                                                                    }
                                                                                }
                                                                            }
                                                                        }
                                                                        Node {
                                                                            id: mixamorig_LeftHandPinky1
                                                                            objectName: "mixamorig:LeftHandPinky1"
                                                                            position: Qt.vector3d(2.49823, 7.3617, 0.0287318)
                                                                            rotation: Qt.quaternion(0.999263, 0.00624524, -0.000236469, -0.0378715)
                                                                            scale: Qt.vector3d(1, 1, 1)
                                                                            Node {
                                                                                id: mixamorig_LeftHandPinky2
                                                                                objectName: "mixamorig:LeftHandPinky2"
                                                                                position: Qt.vector3d(0.000527143, 2.48023, -9.86159e-05)
                                                                                rotation: Qt.quaternion(0.99994, 0.0109985, -1.11901e-07, -8.73169e-10)
                                                                                scale: Qt.vector3d(1, 1, 1)
                                                                                Node {
                                                                                    id: mixamorig_LeftHandPinky3
                                                                                    objectName: "mixamorig:LeftHandPinky3"
                                                                                    position: Qt.vector3d(0.00138307, 1.95107, 2.86722e-05)
                                                                                    rotation: Qt.quaternion(0.999157, -0.0410641, 2.56499e-07, -1.0361e-07)
                                                                                    scale: Qt.vector3d(1, 1, 1)
                                                                                    Node {
                                                                                        id: mixamorig_LeftHandPinky4
                                                                                        objectName: "mixamorig:LeftHandPinky4"
                                                                                        position: Qt.vector3d(-0.00190806, 1.65955, 4.11272e-06)
                                                                                        rotation: Qt.quaternion(1, 1.86264e-09, -6.98492e-10, -6.75209e-09)
                                                                                        scale: Qt.vector3d(1, 1, 1)
                                                                                    }
                                                                                }
                                                                            }
                                                                        }
                                                                    }
                                                                }
                                                            }
                                                        }
                                                    }
                                                }
                                            }
                                        }
                                    }
                                }
                                Node {  // posture pivot (r_shoulder) (scripts/blend_3d_models.py)
                                    position: Qt.vector3d(-3.4146, 7.34324, 0.00466894)
                                    rotation: node._posture_r_shoulder
                                    Node {
                                        position: Qt.vector3d(3.4146, -7.34324, -0.00466894)
                                        Node {
                                            id: mixamorig_RightShoulder
                                            objectName: "mixamorig:RightShoulder"
                                            position: Qt.vector3d(-3.4146, 7.34324, 0.00466894)
                                            rotation: Qt.quaternion(0.41485, 0.573223, -0.414282, 0.572438)
                                            scale: Qt.vector3d(1, 1, 1)
                                            Node {  // posture pivot (r_arm) (scripts/blend_3d_models.py)
                                                position: Qt.vector3d(-1.06171e-07, 7.18972, -9.11974e-06)
                                                rotation: node._posture_r_arm
                                                Node {
                                                    position: Qt.vector3d(1.06171e-07, -7.18972, 9.11974e-06)
                                                    Node {
                                                        id: mixamorig_RightArm
                                                        objectName: "mixamorig:RightArm"
                                                        position: Qt.vector3d(-1.06171e-07, 7.18972, -9.11974e-06)
                                                        rotation: Qt.quaternion(0.988745, -0.149585, 0.000398326, -0.00263316)
                                                        scale: Qt.vector3d(1, 1, 1)
                                                        Node {  // posture pivot (r_forearm) (scripts/blend_3d_models.py)
                                                            position: Qt.vector3d(1.08778e-06, 24.2027, 4.53671e-06)
                                                            rotation: node._posture_r_forearm
                                                            Node {
                                                                position: Qt.vector3d(-1.08778e-06, -24.2027, -4.53671e-06)
                                                                Node {
                                                                    id: mixamorig_RightForeArm
                                                                    objectName: "mixamorig:RightForeArm"
                                                                    position: Qt.vector3d(1.08778e-06, 24.2027, 4.53671e-06)
                                                                    rotation: Qt.quaternion(0.999882, -0.00861323, 0.000109291, -0.012693)
                                                                    scale: Qt.vector3d(1, 1, 1)
                                                                    Node {
                                                                        id: mixamorig_RightHand
                                                                        objectName: "mixamorig:RightHand"
                                                                        position: Qt.vector3d(2.87294e-05, 21.5956, -7.22773e-05)
                                                                        rotation: Qt.quaternion(0.997856, -0.0195311, -0.0549554, 0.0296934)
                                                                        scale: Qt.vector3d(1, 1, 1)
                                                                        Node {
                                                                            id: mixamorig_RightHandThumb1
                                                                            objectName: "mixamorig:RightHandThumb1"
                                                                            position: Qt.vector3d(2.16542, 2.1353, 1.17453)
                                                                            rotation: Qt.quaternion(0.937005, 0.177357, -0.0559684, -0.295691)
                                                                            scale: Qt.vector3d(1, 1, 1)
                                                                            Node {
                                                                                id: mixamorig_RightHandThumb2
                                                                                objectName: "mixamorig:RightHandThumb2"
                                                                                position: Qt.vector3d(0.438066, 2.57091, -3.39746e-05)
                                                                                rotation: Qt.quaternion(0.999311, -0.0371256, -5.219e-08, 4.58527e-07)
                                                                                scale: Qt.vector3d(1, 1, 1)
                                                                                Node {
                                                                                    id: mixamorig_RightHandThumb3
                                                                                    objectName: "mixamorig:RightHandThumb3"
                                                                                    position: Qt.vector3d(-0.0520654, 3.05929, 5.93662e-05)
                                                                                    rotation: Qt.quaternion(0.999957, -0.00928041, 1.04313e-07, -3.80927e-07)
                                                                                    scale: Qt.vector3d(1, 1, 1)
                                                                                    Node {
                                                                                        id: mixamorig_RightHandThumb4
                                                                                        objectName: "mixamorig:RightHandThumb4"
                                                                                        position: Qt.vector3d(-0.385997, 2.62522, -7.98702e-06)
                                                                                        rotation: Qt.quaternion(1, -1.86265e-08, -3.72529e-09, 9.31323e-10)
                                                                                        scale: Qt.vector3d(1, 1, 1)
                                                                                    }
                                                                                }
                                                                            }
                                                                        }
                                                                        Node {
                                                                            id: mixamorig_RightHandIndex1
                                                                            objectName: "mixamorig:RightHandIndex1"
                                                                            position: Qt.vector3d(2.56697, 7.10503, 0.0394953)
                                                                            rotation: Qt.quaternion(0.99781, 0.0171969, -0.00110075, -0.0638608)
                                                                            scale: Qt.vector3d(1, 1, 1)
                                                                            Node {
                                                                                id: mixamorig_RightHandIndex2
                                                                                objectName: "mixamorig:RightHandIndex2"
                                                                                position: Qt.vector3d(-0.00100493, 2.94928, -4.86076e-05)
                                                                                rotation: Qt.quaternion(0.99979, 0.0205124, 2.31621e-07, 3.18754e-08)
                                                                                scale: Qt.vector3d(1, 1, 1)
                                                                                Node {
                                                                                    id: mixamorig_RightHandIndex3
                                                                                    objectName: "mixamorig:RightHandIndex3"
                                                                                    position: Qt.vector3d(-0.00553989, 2.80157, 5.07236e-05)
                                                                                    rotation: Qt.quaternion(0.99823, -0.0594716, -3.19893e-07, -1.94875e-07)
                                                                                    scale: Qt.vector3d(1, 1, 1)
                                                                                    Node {
                                                                                        id: mixamorig_RightHandIndex4
                                                                                        objectName: "mixamorig:RightHandIndex4"
                                                                                        position: Qt.vector3d(0.00654435, 2.36353, 1.37687e-05)
                                                                                        rotation: Qt.quaternion(1, 1.20606e-07, -6.28643e-09, 2.79397e-09)
                                                                                    }
                                                                                }
                                                                            }
                                                                        }
                                                                        Node {
                                                                            id: mixamorig_RightHandMiddle1
                                                                            objectName: "mixamorig:RightHandMiddle1"
                                                                            position: Qt.vector3d(0.8361, 7.26278, -0.110125)
                                                                            rotation: Qt.quaternion(0.999842, 0.00516799, -8.78916e-05, -0.0170259)
                                                                            Node {
                                                                                id: mixamorig_RightHandMiddle2
                                                                                objectName: "mixamorig:RightHandMiddle2"
                                                                                position: Qt.vector3d(0.00927627, 3.31109, 8.97795e-06)
                                                                                rotation: Qt.quaternion(0.999443, 0.0333633, 7.72318e-08, 4.38111e-08)
                                                                                scale: Qt.vector3d(1, 1, 1)
                                                                                Node {
                                                                                    id: mixamorig_RightHandMiddle3
                                                                                    objectName: "mixamorig:RightHandMiddle3"
                                                                                    position: Qt.vector3d(-4.87566e-05, 3.1892, -7.28667e-06)
                                                                                    rotation: Qt.quaternion(0.99915, 0.0412301, -1.88731e-07, -7.15835e-09)
                                                                                    scale: Qt.vector3d(1, 1, 1)
                                                                                    Node {
                                                                                        id: mixamorig_RightHandMiddle4
                                                                                        objectName: "mixamorig:RightHandMiddle4"
                                                                                        position: Qt.vector3d(-0.00922942, 2.69151, 2.38419e-07)
                                                                                        rotation: Qt.quaternion(1, 7.75617e-09, -4.88944e-09, 0)
                                                                                    }
                                                                                }
                                                                            }
                                                                        }
                                                                        Node {
                                                                            id: mixamorig_RightHandRing1
                                                                            objectName: "mixamorig:RightHandRing1"
                                                                            position: Qt.vector3d(-0.985297, 7.49269, -0.0188341)
                                                                            rotation: Qt.quaternion(0.999927, -0.00775872, -7.16869e-05, 0.00921284)
                                                                            scale: Qt.vector3d(1, 1, 1)
                                                                            Node {
                                                                                id: mixamorig_RightHandRing2
                                                                                objectName: "mixamorig:RightHandRing2"
                                                                                position: Qt.vector3d(0.00149369, 2.81555, 2.52649e-05)
                                                                                rotation: Qt.quaternion(0.999981, 0.00618748, -1.4785e-08, 4.85461e-08)
                                                                                scale: Qt.vector3d(1, 1, 1)
                                                                                Node {
                                                                                    id: mixamorig_RightHandRing3
                                                                                    objectName: "mixamorig:RightHandRing3"
                                                                                    position: Qt.vector3d(-5.98431e-05, 2.73568, -7.18608e-05)
                                                                                    rotation: Qt.quaternion(0.999977, 0.00680174, -1.38014e-07, -4.69747e-08)
                                                                                    scale: Qt.vector3d(1, 1, 1)
                                                                                    Node {
                                                                                        id: mixamorig_RightHandRing4
                                                                                        objectName: "mixamorig:RightHandRing4"
                                                                                        position: Qt.vector3d(-0.00143266, 2.35318, 1.77324e-06)
                                                                                        rotation: Qt.quaternion(1, 5.47152e-08, -4.39468e-09, -4.19095e-09)
                                                                                        scale: Qt.vector3d(1, 1, 1)
                                                                                    }
                                                                                }
                                                                            }
                                                                        }
                                                                        Node {
                                                                            id: mixamorig_RightHandPinky1
                                                                            objectName: "mixamorig:RightHandPinky1"
                                                                            position: Qt.vector3d(-2.4178, 7.44183, 0.0910633)
                                                                            rotation: Qt.quaternion(0.999151, -0.0109067, -0.000434105, 0.0397387)
                                                                            scale: Qt.vector3d(1, 1, 1)
                                                                            Node {
                                                                                id: mixamorig_RightHandPinky2
                                                                                objectName: "mixamorig:RightHandPinky2"
                                                                                position: Qt.vector3d(-0.00070405, 2.44933, -1.70469e-05)
                                                                                rotation: Qt.quaternion(0.99942, 0.0340656, -7.28018e-08, 1.64823e-07)
                                                                                scale: Qt.vector3d(1, 1, 1)
                                                                                Node {
                                                                                    id: mixamorig_RightHandPinky3
                                                                                    objectName: "mixamorig:RightHandPinky3"
                                                                                    position: Qt.vector3d(-0.0064044, 1.96604, -1.10865e-05)
                                                                                    rotation: Qt.quaternion(0.996383, -0.0849779, 9.74428e-08, 7.09718e-08)
                                                                                    scale: Qt.vector3d(1, 1, 1)
                                                                                    Node {
                                                                                        id: mixamorig_RightHandPinky4
                                                                                        objectName: "mixamorig:RightHandPinky4"
                                                                                        position: Qt.vector3d(0.00710368, 1.61209, -6.79493e-06)
                                                                                        rotation: Qt.quaternion(1, 4.06522e-07, 1.86264e-08, -3.44589e-08)
                                                                                        scale: Qt.vector3d(1, 1, 1)
                                                                                    }
                                                                                }
                                                                            }
                                                                        }
                                                                    }
                                                                }
                                                            }
                                                        }
                                                    }
                                                }
                                            }
                                        }
                                    }
                                }
                            }
                        }
                    }
                }
            }
            Node {
                id: mixamorig_LeftUpLeg
                objectName: "mixamorig:LeftUpLeg"
                position: Qt.vector3d(6.62018, -8.81686, -0.447179)
                rotation: Qt.quaternion(-0.0328691, 0.000255565, 0.00779121, 0.999429)
                scale: Qt.vector3d(1, 1, 1)
                Node {
                    id: mixamorig_LeftLeg
                    objectName: "mixamorig:LeftLeg"
                    position: Qt.vector3d(-0.372251, 36.1852, 0.0883403)
                    rotation: Qt.quaternion(0.999772, 0.00322058, -6.89945e-05, -0.0211)
                    scale: Qt.vector3d(1, 1, 1)
                    Node {
                        id: mixamorig_LeftFoot
                        objectName: "mixamorig:LeftFoot"
                        position: Qt.vector3d(3.24444e-06, 46.2631, -6.78096e-06)
                        rotation: Qt.quaternion(0.908104, 0.418001, 0.0226549, -0.010428)
                        scale: Qt.vector3d(1, 1, 1)
                        Node {
                            id: mixamorig_LeftToeBase
                            objectName: "mixamorig:LeftToeBase"
                            position: Qt.vector3d(-9.89623e-06, 16.3686, -2.68221e-06)
                            rotation: Qt.quaternion(0.94411, 0.32843, -0.0265334, 0.00923018)
                            scale: Qt.vector3d(1, 1, 1)
                            Node {
                                id: mixamorig_LeftToe_End
                                objectName: "mixamorig:LeftToe_End"
                                position: Qt.vector3d(1.62981e-06, 6.66502, -8.9407e-08)
                                rotation: Qt.quaternion(1, -2.14568e-08, 1.38985e-07, 2.35013e-09)
                                scale: Qt.vector3d(1, 1, 1)
                            }
                        }
                    }
                }
            }
            Node {
                id: mixamorig_RightUpLeg
                objectName: "mixamorig:RightUpLeg"
                position: Qt.vector3d(-6.62017, -8.81681, -0.447182)
                rotation: Qt.quaternion(0.032873, -0.000116836, 0.00356598, 0.999453)
                scale: Qt.vector3d(1.00001, 1, 1)
                Node {
                    id: mixamorig_RightLeg
                    objectName: "mixamorig:RightLeg"
                    position: Qt.vector3d(0.372108, 36.1839, 0.496157)
                    rotation: Qt.quaternion(0.999777, 0.000455563, 1.0438e-05, 0.0211011)
                    scale: Qt.vector3d(1, 1, 1)
                    Node {
                        id: mixamorig_RightFoot
                        objectName: "mixamorig:RightFoot"
                        position: Qt.vector3d(7.59507e-06, 46.2533, -8.17206e-07)
                        rotation: Qt.quaternion(0.900088, 0.435081, -0.0210477, 0.0101738)
                        scale: Qt.vector3d(1, 1, 1)
                        Node {
                            id: mixamorig_RightToeBase
                            objectName: "mixamorig:RightToeBase"
                            position: Qt.vector3d(3.93018e-07, 16.8634, 2.98023e-08)
                            rotation: Qt.quaternion(0.947994, 0.317175, 0.0252087, -0.00843404)
                            scale: Qt.vector3d(1, 1, 1)
                            Node {
                                id: mixamorig_RightToe_End
                                objectName: "mixamorig:RightToe_End"
                                position: Qt.vector3d(-3.65078e-07, 6.67757, -2.98023e-08)
                                rotation: Qt.quaternion(1, -5.6396e-08, 8.51287e-09, -1.41677e-07)
                                scale: Qt.vector3d(1, 1, 1)
                            }
                        }
                    }
                }
            }
        }
    }

    // Animations: one Timeline per action, picked by currentAction.
    Timeline {
        id: idle_timeline
        objectName: "idle"
        property real framesPerSecond: 1000
        startFrame: 0
        endFrame: 2500
        currentFrame: 0
        enabled: false  // sampled by the blend tree below instead
        KeyframeGroup {
            target: mixamorig_Head
            property: "rotation"
            keyframeSource: "animations/mixamorig_Head_rotation_idle.qad"
        }
        KeyframeGroup {
            target: mixamorig_HeadTop_End
            property: "rotation"
            keyframeSource: "animations/mixamorig_HeadTop_End_rotation_idle.qad"
        }
        KeyframeGroup {
            target: mixamorig_Hips
            property: "position"
            keyframeSource: "animations/mixamorig_Hips_position_idle.qad"
        }
        KeyframeGroup {
            target: mixamorig_Hips
            property: "rotation"
            keyframeSource: "animations/mixamorig_Hips_rotation_idle.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftArm_rotation_idle.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftFoot
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftFoot_rotation_idle.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftForeArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftForeArm_rotation_idle.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHand
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHand_rotation_idle.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex1_rotation_idle.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex2_rotation_idle.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex3_rotation_idle.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex4_rotation_idle.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle1_rotation_idle.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle2_rotation_idle.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle3_rotation_idle.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle4_rotation_idle.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky1_rotation_idle.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky2_rotation_idle.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky3_rotation_idle.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky4_rotation_idle.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing1_rotation_idle.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing2_rotation_idle.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing3_rotation_idle.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing4_rotation_idle.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb1_rotation_idle.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb2_rotation_idle.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb3_rotation_idle.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb4_rotation_idle.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftLeg_rotation_idle.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftShoulder
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftShoulder_rotation_idle.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftToe_End
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftToe_End_rotation_idle.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftToeBase
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftToeBase_rotation_idle.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftUpLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftUpLeg_rotation_idle.qad"
        }
        KeyframeGroup {
            target: mixamorig_Neck
            property: "rotation"
            keyframeSource: "animations/mixamorig_Neck_rotation_idle.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightArm_rotation_idle.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightFoot
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightFoot_rotation_idle.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightForeArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightForeArm_rotation_idle.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHand
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHand_rotation_idle.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex1_rotation_idle.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex2_rotation_idle.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex3_rotation_idle.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex4_rotation_idle.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle1_rotation_idle.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle2_rotation_idle.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle3_rotation_idle.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle4_rotation_idle.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky1_rotation_idle.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky2_rotation_idle.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky3_rotation_idle.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky4_rotation_idle.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing1_rotation_idle.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing2_rotation_idle.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing3_rotation_idle.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing4_rotation_idle.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb1_rotation_idle.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb2_rotation_idle.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb3_rotation_idle.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb4_rotation_idle.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightLeg_rotation_idle.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightShoulder
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightShoulder_rotation_idle.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightToe_End
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightToe_End_rotation_idle.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightToeBase
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightToeBase_rotation_idle.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightUpLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightUpLeg_rotation_idle.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine1
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine1_rotation_idle.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine2
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine2_rotation_idle.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine_rotation_idle.qad"
        }
    }
    TimelineAnimation {
        id: idle_timeline_anim
        duration: 2500 / node.tempo
        from: 0
        to: 2500
        running: true
        loops: Animation.Infinite
    }
    TimelineAnimationNode { id: clip_idle_timeline; timeline: idle_timeline; animation: idle_timeline_anim }
    Timeline {
        id: walk_timeline
        objectName: "walk"
        property real framesPerSecond: 1000
        startFrame: 0
        endFrame: 967
        currentFrame: 0
        enabled: false  // sampled by the blend tree below instead
        KeyframeGroup {
            target: mixamorig_Head
            property: "rotation"
            keyframeSource: "animations/mixamorig_Head_rotation_walk.qad"
        }
        KeyframeGroup {
            target: mixamorig_HeadTop_End
            property: "rotation"
            keyframeSource: "animations/mixamorig_HeadTop_End_rotation_walk.qad"
        }
        KeyframeGroup {
            target: mixamorig_Hips
            property: "position"
            keyframeSource: "animations/mixamorig_Hips_position_walk.qad"
        }
        KeyframeGroup {
            target: mixamorig_Hips
            property: "rotation"
            keyframeSource: "animations/mixamorig_Hips_rotation_walk.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftArm_rotation_walk.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftFoot
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftFoot_rotation_walk.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftForeArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftForeArm_rotation_walk.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHand
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHand_rotation_walk.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex1_rotation_walk.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex2_rotation_walk.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex3_rotation_walk.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex4_rotation_walk.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle1_rotation_walk.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle2_rotation_walk.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle3_rotation_walk.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle4_rotation_walk.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky1_rotation_walk.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky2_rotation_walk.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky3_rotation_walk.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky4_rotation_walk.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing1_rotation_walk.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing2_rotation_walk.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing3_rotation_walk.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing4_rotation_walk.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb1_rotation_walk.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb2_rotation_walk.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb3_rotation_walk.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb4_rotation_walk.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftLeg_rotation_walk.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftShoulder
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftShoulder_rotation_walk.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftToe_End
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftToe_End_rotation_walk.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftToeBase
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftToeBase_rotation_walk.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftUpLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftUpLeg_rotation_walk.qad"
        }
        KeyframeGroup {
            target: mixamorig_Neck
            property: "rotation"
            keyframeSource: "animations/mixamorig_Neck_rotation_walk.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightArm_rotation_walk.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightFoot
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightFoot_rotation_walk.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightForeArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightForeArm_rotation_walk.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHand
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHand_rotation_walk.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex1_rotation_walk.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex2_rotation_walk.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex3_rotation_walk.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex4_rotation_walk.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle1_rotation_walk.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle2_rotation_walk.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle3_rotation_walk.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle4_rotation_walk.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky1_rotation_walk.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky2_rotation_walk.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky3_rotation_walk.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky4_rotation_walk.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing1_rotation_walk.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing2_rotation_walk.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing3_rotation_walk.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing4_rotation_walk.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb1_rotation_walk.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb2_rotation_walk.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb3_rotation_walk.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb4_rotation_walk.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightLeg_rotation_walk.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightShoulder
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightShoulder_rotation_walk.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightToe_End
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightToe_End_rotation_walk.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightToeBase
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightToeBase_rotation_walk.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightUpLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightUpLeg_rotation_walk.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine1
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine1_rotation_walk.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine2
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine2_rotation_walk.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine_rotation_walk.qad"
        }
    }
    TimelineAnimation {
        id: walk_timeline_anim
        duration: 967 / node.tempo
        from: 0
        to: 967
        running: false
        loops: Animation.Infinite
    }
    TimelineAnimationNode { id: clip_walk_timeline; timeline: walk_timeline; animation: walk_timeline_anim }
    Timeline {
        id: run_timeline
        objectName: "run"
        property real framesPerSecond: 1000
        startFrame: 0
        endFrame: 700
        currentFrame: 0
        enabled: false  // sampled by the blend tree below instead
        KeyframeGroup {
            target: mixamorig_Head
            property: "rotation"
            keyframeSource: "animations/mixamorig_Head_rotation_run.qad"
        }
        KeyframeGroup {
            target: mixamorig_HeadTop_End
            property: "rotation"
            keyframeSource: "animations/mixamorig_HeadTop_End_rotation_run.qad"
        }
        KeyframeGroup {
            target: mixamorig_Hips
            property: "position"
            keyframeSource: "animations/mixamorig_Hips_position_run.qad"
        }
        KeyframeGroup {
            target: mixamorig_Hips
            property: "rotation"
            keyframeSource: "animations/mixamorig_Hips_rotation_run.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftArm_rotation_run.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftFoot
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftFoot_rotation_run.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftForeArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftForeArm_rotation_run.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHand
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHand_rotation_run.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex1_rotation_run.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex2_rotation_run.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex3_rotation_run.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex4_rotation_run.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle1_rotation_run.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle2_rotation_run.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle3_rotation_run.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle4_rotation_run.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky1_rotation_run.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky2_rotation_run.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky3_rotation_run.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky4_rotation_run.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing1_rotation_run.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing2_rotation_run.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing3_rotation_run.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing4_rotation_run.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb1_rotation_run.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb2_rotation_run.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb3_rotation_run.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb4_rotation_run.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftLeg_rotation_run.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftShoulder
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftShoulder_rotation_run.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftToe_End
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftToe_End_rotation_run.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftToeBase
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftToeBase_rotation_run.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftUpLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftUpLeg_rotation_run.qad"
        }
        KeyframeGroup {
            target: mixamorig_Neck
            property: "rotation"
            keyframeSource: "animations/mixamorig_Neck_rotation_run.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightArm_rotation_run.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightFoot
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightFoot_rotation_run.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightForeArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightForeArm_rotation_run.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHand
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHand_rotation_run.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex1_rotation_run.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex2_rotation_run.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex3_rotation_run.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex4_rotation_run.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle1_rotation_run.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle2_rotation_run.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle3_rotation_run.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle4_rotation_run.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky1_rotation_run.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky2_rotation_run.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky3_rotation_run.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky4_rotation_run.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing1_rotation_run.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing2_rotation_run.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing3_rotation_run.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing4_rotation_run.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb1_rotation_run.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb2_rotation_run.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb3_rotation_run.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb4_rotation_run.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightLeg_rotation_run.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightShoulder
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightShoulder_rotation_run.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightToe_End
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightToe_End_rotation_run.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightToeBase
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightToeBase_rotation_run.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightUpLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightUpLeg_rotation_run.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine1
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine1_rotation_run.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine2
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine2_rotation_run.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine_rotation_run.qad"
        }
    }
    TimelineAnimation {
        id: run_timeline_anim
        duration: 700 / node.tempo
        from: 0
        to: 700
        running: false
        loops: Animation.Infinite
    }
    TimelineAnimationNode { id: clip_run_timeline; timeline: run_timeline; animation: run_timeline_anim }
    Timeline {
        id: pose_timeline
        objectName: "pose"
        property real framesPerSecond: 1000
        startFrame: 0
        endFrame: 67
        currentFrame: 0
        enabled: false  // sampled by the blend tree below instead
        KeyframeGroup {
            target: mixamorig_Head
            property: "rotation"
            keyframeSource: "animations/mixamorig_Head_rotation_sad.qad"
        }
        KeyframeGroup {
            target: mixamorig_HeadTop_End
            property: "rotation"
            keyframeSource: "animations/mixamorig_HeadTop_End_rotation_sad.qad"
        }
        KeyframeGroup {
            target: mixamorig_Hips
            property: "position"
            keyframeSource: "animations/mixamorig_Hips_position_sad.qad"
        }
        KeyframeGroup {
            target: mixamorig_Hips
            property: "rotation"
            keyframeSource: "animations/mixamorig_Hips_rotation_sad.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftArm_rotation_sad.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftFoot
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftFoot_rotation_sad.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftForeArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftForeArm_rotation_sad.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHand
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHand_rotation_sad.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex1_rotation_sad.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex2_rotation_sad.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex3_rotation_sad.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex4_rotation_sad.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle1_rotation_sad.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle2_rotation_sad.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle3_rotation_sad.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle4_rotation_sad.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky1_rotation_sad.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky2_rotation_sad.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky3_rotation_sad.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky4_rotation_sad.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing1_rotation_sad.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing2_rotation_sad.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing3_rotation_sad.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing4_rotation_sad.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb1_rotation_sad.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb2_rotation_sad.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb3_rotation_sad.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb4_rotation_sad.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftLeg_rotation_sad.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftShoulder
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftShoulder_rotation_sad.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftToe_End
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftToe_End_rotation_sad.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftToeBase
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftToeBase_rotation_sad.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftUpLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftUpLeg_rotation_sad.qad"
        }
        KeyframeGroup {
            target: mixamorig_Neck
            property: "rotation"
            keyframeSource: "animations/mixamorig_Neck_rotation_sad.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightArm_rotation_sad.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightFoot
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightFoot_rotation_sad.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightForeArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightForeArm_rotation_sad.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHand
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHand_rotation_sad.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex1_rotation_sad.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex2_rotation_sad.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex3_rotation_sad.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex4_rotation_sad.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle1_rotation_sad.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle2_rotation_sad.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle3_rotation_sad.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle4_rotation_sad.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky1_rotation_sad.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky2_rotation_sad.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky3_rotation_sad.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky4_rotation_sad.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing1_rotation_sad.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing2_rotation_sad.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing3_rotation_sad.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing4_rotation_sad.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb1_rotation_sad.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb2_rotation_sad.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb3_rotation_sad.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb4_rotation_sad.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightLeg_rotation_sad.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightShoulder
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightShoulder_rotation_sad.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightToe_End
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightToe_End_rotation_sad.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightToeBase
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightToeBase_rotation_sad.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightUpLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightUpLeg_rotation_sad.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine1
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine1_rotation_sad.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine2
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine2_rotation_sad.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine_rotation_sad.qad"
        }
    }
    TimelineAnimation {
        id: pose_timeline_anim
        duration: 1500 / node.tempo
        from: 0
        to: 67
        running: false
        loops: 1
        easing.type: Easing.OutCubic
    }
    TimelineAnimationNode { id: clip_pose_timeline; timeline: pose_timeline; animation: pose_timeline_anim }
    Timeline {
        id: sit_timeline
        objectName: "sit"
        property real framesPerSecond: 1000
        startFrame: 0
        endFrame: 4200
        currentFrame: 0
        enabled: false  // sampled by the blend tree below instead
        KeyframeGroup {
            target: mixamorig_Head
            property: "rotation"
            keyframeSource: "animations/mixamorig_Head_rotation_sit.qad"
        }
        KeyframeGroup {
            target: mixamorig_HeadTop_End
            property: "rotation"
            keyframeSource: "animations/mixamorig_HeadTop_End_rotation_sit.qad"
        }
        KeyframeGroup {
            target: mixamorig_Hips
            property: "position"
            keyframeSource: "animations/mixamorig_Hips_position_sit.qad"
        }
        KeyframeGroup {
            target: mixamorig_Hips
            property: "rotation"
            keyframeSource: "animations/mixamorig_Hips_rotation_sit.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftArm_rotation_sit.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftFoot
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftFoot_rotation_sit.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftForeArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftForeArm_rotation_sit.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHand
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHand_rotation_sit.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex1_rotation_sit.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex2_rotation_sit.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex3_rotation_sit.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex4_rotation_sit.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle1_rotation_sit.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle2_rotation_sit.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle3_rotation_sit.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle4_rotation_sit.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky1_rotation_sit.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky2_rotation_sit.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky3_rotation_sit.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky4_rotation_sit.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing1_rotation_sit.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing2_rotation_sit.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing3_rotation_sit.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing4_rotation_sit.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb1_rotation_sit.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb2_rotation_sit.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb3_rotation_sit.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb4_rotation_sit.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftLeg_rotation_sit.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftShoulder
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftShoulder_rotation_sit.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftToe_End
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftToe_End_rotation_sit.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftToeBase
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftToeBase_rotation_sit.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftUpLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftUpLeg_rotation_sit.qad"
        }
        KeyframeGroup {
            target: mixamorig_Neck
            property: "rotation"
            keyframeSource: "animations/mixamorig_Neck_rotation_sit.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightArm_rotation_sit.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightFoot
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightFoot_rotation_sit.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightForeArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightForeArm_rotation_sit.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHand
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHand_rotation_sit.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex1_rotation_sit.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex2_rotation_sit.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex3_rotation_sit.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex4_rotation_sit.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle1_rotation_sit.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle2_rotation_sit.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle3_rotation_sit.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle4_rotation_sit.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky1_rotation_sit.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky2_rotation_sit.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky3_rotation_sit.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky4_rotation_sit.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing1_rotation_sit.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing2_rotation_sit.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing3_rotation_sit.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing4_rotation_sit.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb1_rotation_sit.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb2_rotation_sit.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb3_rotation_sit.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb4_rotation_sit.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightLeg_rotation_sit.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightShoulder
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightShoulder_rotation_sit.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightToe_End
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightToe_End_rotation_sit.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightToeBase
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightToeBase_rotation_sit.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightUpLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightUpLeg_rotation_sit.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine1
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine1_rotation_sit.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine2
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine2_rotation_sit.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine_rotation_sit.qad"
        }
    }
    TimelineAnimation {
        id: sit_timeline_anim
        duration: 4200 / node.tempo
        from: 0
        to: 4200
        running: false
        loops: Animation.Infinite
    }
    TimelineAnimationNode { id: clip_sit_timeline; timeline: sit_timeline; animation: sit_timeline_anim }
    Timeline {
        id: sit_sleep_timeline
        objectName: "sit_sleep"
        property real framesPerSecond: 1000
        startFrame: 0
        endFrame: 4200
        currentFrame: 0
        enabled: false  // sampled by the blend tree below instead
        KeyframeGroup {
            target: mixamorig_Head
            property: "rotation"
            keyframeSource: "animations/mixamorig_Head_rotation_sitSleep.qad"
        }
        KeyframeGroup {
            target: mixamorig_HeadTop_End
            property: "rotation"
            keyframeSource: "animations/mixamorig_HeadTop_End_rotation_sitSleep.qad"
        }
        KeyframeGroup {
            target: mixamorig_Hips
            property: "position"
            keyframeSource: "animations/mixamorig_Hips_position_sitSleep.qad"
        }
        KeyframeGroup {
            target: mixamorig_Hips
            property: "rotation"
            keyframeSource: "animations/mixamorig_Hips_rotation_sitSleep.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftArm_rotation_sitSleep.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftFoot
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftFoot_rotation_sitSleep.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftForeArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftForeArm_rotation_sitSleep.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHand
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHand_rotation_sitSleep.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex1_rotation_sitSleep.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex2_rotation_sitSleep.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex3_rotation_sitSleep.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex4_rotation_sitSleep.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle1_rotation_sitSleep.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle2_rotation_sitSleep.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle3_rotation_sitSleep.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle4_rotation_sitSleep.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky1_rotation_sitSleep.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky2_rotation_sitSleep.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky3_rotation_sitSleep.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky4_rotation_sitSleep.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing1_rotation_sitSleep.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing2_rotation_sitSleep.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing3_rotation_sitSleep.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing4_rotation_sitSleep.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb1_rotation_sitSleep.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb2_rotation_sitSleep.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb3_rotation_sitSleep.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb4_rotation_sitSleep.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftLeg_rotation_sitSleep.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftShoulder
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftShoulder_rotation_sitSleep.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftToe_End
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftToe_End_rotation_sitSleep.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftToeBase
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftToeBase_rotation_sitSleep.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftUpLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftUpLeg_rotation_sitSleep.qad"
        }
        KeyframeGroup {
            target: mixamorig_Neck
            property: "rotation"
            keyframeSource: "animations/mixamorig_Neck_rotation_sitSleep.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightArm_rotation_sitSleep.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightFoot
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightFoot_rotation_sitSleep.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightForeArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightForeArm_rotation_sitSleep.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHand
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHand_rotation_sitSleep.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex1_rotation_sitSleep.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex2_rotation_sitSleep.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex3_rotation_sitSleep.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex4_rotation_sitSleep.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle1_rotation_sitSleep.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle2_rotation_sitSleep.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle3_rotation_sitSleep.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle4_rotation_sitSleep.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky1_rotation_sitSleep.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky2_rotation_sitSleep.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky3_rotation_sitSleep.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky4_rotation_sitSleep.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing1_rotation_sitSleep.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing2_rotation_sitSleep.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing3_rotation_sitSleep.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing4_rotation_sitSleep.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb1_rotation_sitSleep.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb2_rotation_sitSleep.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb3_rotation_sitSleep.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb4_rotation_sitSleep.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightLeg_rotation_sitSleep.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightShoulder
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightShoulder_rotation_sitSleep.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightToe_End
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightToe_End_rotation_sitSleep.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightToeBase
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightToeBase_rotation_sitSleep.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightUpLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightUpLeg_rotation_sitSleep.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine1
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine1_rotation_sitSleep.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine2
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine2_rotation_sitSleep.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine_rotation_sitSleep.qad"
        }
    }
    TimelineAnimation {
        id: sit_sleep_timeline_anim
        duration: 4200 / node.tempo
        from: 0
        to: 4200
        running: false
        loops: Animation.Infinite
    }
    TimelineAnimationNode { id: clip_sit_sleep_timeline; timeline: sit_sleep_timeline; animation: sit_sleep_timeline_anim }
    Timeline {
        id: perch_timeline
        objectName: "perch"
        property real framesPerSecond: 1000
        startFrame: 0
        endFrame: 4800
        currentFrame: 0
        enabled: false  // sampled by the blend tree below instead
        KeyframeGroup {
            target: mixamorig_Head
            property: "rotation"
            keyframeSource: "animations/mixamorig_Head_rotation_perch.qad"
        }
        KeyframeGroup {
            target: mixamorig_HeadTop_End
            property: "rotation"
            keyframeSource: "animations/mixamorig_HeadTop_End_rotation_perch.qad"
        }
        KeyframeGroup {
            target: mixamorig_Hips
            property: "position"
            keyframeSource: "animations/mixamorig_Hips_position_perch.qad"
        }
        KeyframeGroup {
            target: mixamorig_Hips
            property: "rotation"
            keyframeSource: "animations/mixamorig_Hips_rotation_perch.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftArm_rotation_perch.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftFoot
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftFoot_rotation_perch.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftForeArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftForeArm_rotation_perch.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHand
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHand_rotation_perch.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex1_rotation_perch.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex2_rotation_perch.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex3_rotation_perch.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex4_rotation_perch.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle1_rotation_perch.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle2_rotation_perch.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle3_rotation_perch.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle4_rotation_perch.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky1_rotation_perch.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky2_rotation_perch.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky3_rotation_perch.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky4_rotation_perch.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing1_rotation_perch.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing2_rotation_perch.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing3_rotation_perch.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing4_rotation_perch.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb1_rotation_perch.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb2_rotation_perch.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb3_rotation_perch.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb4_rotation_perch.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftLeg_rotation_perch.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftShoulder
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftShoulder_rotation_perch.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftToe_End
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftToe_End_rotation_perch.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftToeBase
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftToeBase_rotation_perch.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftUpLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftUpLeg_rotation_perch.qad"
        }
        KeyframeGroup {
            target: mixamorig_Neck
            property: "rotation"
            keyframeSource: "animations/mixamorig_Neck_rotation_perch.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightArm_rotation_perch.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightFoot
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightFoot_rotation_perch.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightForeArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightForeArm_rotation_perch.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHand
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHand_rotation_perch.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex1_rotation_perch.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex2_rotation_perch.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex3_rotation_perch.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex4_rotation_perch.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle1_rotation_perch.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle2_rotation_perch.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle3_rotation_perch.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle4_rotation_perch.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky1_rotation_perch.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky2_rotation_perch.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky3_rotation_perch.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky4_rotation_perch.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing1_rotation_perch.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing2_rotation_perch.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing3_rotation_perch.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing4_rotation_perch.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb1_rotation_perch.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb2_rotation_perch.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb3_rotation_perch.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb4_rotation_perch.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightLeg_rotation_perch.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightShoulder
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightShoulder_rotation_perch.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightToe_End
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightToe_End_rotation_perch.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightToeBase
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightToeBase_rotation_perch.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightUpLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightUpLeg_rotation_perch.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine1
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine1_rotation_perch.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine2
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine2_rotation_perch.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine_rotation_perch.qad"
        }
    }
    TimelineAnimation {
        id: perch_timeline_anim
        duration: 4800 / node.tempo
        from: 0
        to: 4800
        running: false
        loops: Animation.Infinite
    }
    TimelineAnimationNode { id: clip_perch_timeline; timeline: perch_timeline; animation: perch_timeline_anim }
    Timeline {
        id: bow_timeline
        objectName: "bow"
        property real framesPerSecond: 1000
        startFrame: 0
        endFrame: 1800
        currentFrame: 0
        enabled: false  // sampled by the blend tree below instead
        KeyframeGroup {
            target: mixamorig_Head
            property: "rotation"
            keyframeSource: "animations/mixamorig_Head_rotation_bow.qad"
        }
        KeyframeGroup {
            target: mixamorig_HeadTop_End
            property: "rotation"
            keyframeSource: "animations/mixamorig_HeadTop_End_rotation_bow.qad"
        }
        KeyframeGroup {
            target: mixamorig_Hips
            property: "position"
            keyframeSource: "animations/mixamorig_Hips_position_bow.qad"
        }
        KeyframeGroup {
            target: mixamorig_Hips
            property: "rotation"
            keyframeSource: "animations/mixamorig_Hips_rotation_bow.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftArm_rotation_bow.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftFoot
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftFoot_rotation_bow.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftForeArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftForeArm_rotation_bow.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHand
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHand_rotation_bow.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex1_rotation_bow.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex2_rotation_bow.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex3_rotation_bow.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex4_rotation_bow.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle1_rotation_bow.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle2_rotation_bow.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle3_rotation_bow.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle4_rotation_bow.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky1_rotation_bow.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky2_rotation_bow.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky3_rotation_bow.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky4_rotation_bow.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing1_rotation_bow.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing2_rotation_bow.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing3_rotation_bow.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing4_rotation_bow.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb1_rotation_bow.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb2_rotation_bow.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb3_rotation_bow.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb4_rotation_bow.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftLeg_rotation_bow.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftShoulder
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftShoulder_rotation_bow.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftToe_End
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftToe_End_rotation_bow.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftToeBase
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftToeBase_rotation_bow.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftUpLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftUpLeg_rotation_bow.qad"
        }
        KeyframeGroup {
            target: mixamorig_Neck
            property: "rotation"
            keyframeSource: "animations/mixamorig_Neck_rotation_bow.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightArm_rotation_bow.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightFoot
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightFoot_rotation_bow.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightForeArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightForeArm_rotation_bow.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHand
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHand_rotation_bow.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex1_rotation_bow.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex2_rotation_bow.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex3_rotation_bow.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex4_rotation_bow.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle1_rotation_bow.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle2_rotation_bow.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle3_rotation_bow.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle4_rotation_bow.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky1_rotation_bow.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky2_rotation_bow.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky3_rotation_bow.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky4_rotation_bow.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing1_rotation_bow.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing2_rotation_bow.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing3_rotation_bow.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing4_rotation_bow.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb1_rotation_bow.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb2_rotation_bow.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb3_rotation_bow.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb4_rotation_bow.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightLeg_rotation_bow.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightShoulder
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightShoulder_rotation_bow.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightToe_End
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightToe_End_rotation_bow.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightToeBase
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightToeBase_rotation_bow.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightUpLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightUpLeg_rotation_bow.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine1
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine1_rotation_bow.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine2
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine2_rotation_bow.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine_rotation_bow.qad"
        }
    }
    TimelineAnimation {
        id: bow_timeline_anim
        duration: 1800 / node.tempo
        from: 0
        to: 1800
        running: false
        loops: 1
        onFinished: if (node.currentAction === "bow") node.currentAction = "idle"
    }
    TimelineAnimationNode { id: clip_bow_timeline; timeline: bow_timeline; animation: bow_timeline_anim }
    Timeline {
        id: thank_you_timeline
        objectName: "thank_you"
        property real framesPerSecond: 1000
        startFrame: 0
        endFrame: 1900
        currentFrame: 0
        enabled: false  // sampled by the blend tree below instead
        KeyframeGroup {
            target: mixamorig_Head
            property: "rotation"
            keyframeSource: "animations/mixamorig_Head_rotation_thankYou.qad"
        }
        KeyframeGroup {
            target: mixamorig_HeadTop_End
            property: "rotation"
            keyframeSource: "animations/mixamorig_HeadTop_End_rotation_thankYou.qad"
        }
        KeyframeGroup {
            target: mixamorig_Hips
            property: "position"
            keyframeSource: "animations/mixamorig_Hips_position_thankYou.qad"
        }
        KeyframeGroup {
            target: mixamorig_Hips
            property: "rotation"
            keyframeSource: "animations/mixamorig_Hips_rotation_thankYou.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftArm_rotation_thankYou.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftFoot
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftFoot_rotation_thankYou.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftForeArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftForeArm_rotation_thankYou.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHand
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHand_rotation_thankYou.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex1_rotation_thankYou.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex2_rotation_thankYou.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex3_rotation_thankYou.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex4_rotation_thankYou.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle1_rotation_thankYou.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle2_rotation_thankYou.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle3_rotation_thankYou.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle4_rotation_thankYou.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky1_rotation_thankYou.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky2_rotation_thankYou.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky3_rotation_thankYou.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky4_rotation_thankYou.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing1_rotation_thankYou.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing2_rotation_thankYou.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing3_rotation_thankYou.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing4_rotation_thankYou.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb1_rotation_thankYou.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb2_rotation_thankYou.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb3_rotation_thankYou.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb4_rotation_thankYou.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftLeg_rotation_thankYou.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftShoulder
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftShoulder_rotation_thankYou.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftToe_End
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftToe_End_rotation_thankYou.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftToeBase
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftToeBase_rotation_thankYou.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftUpLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftUpLeg_rotation_thankYou.qad"
        }
        KeyframeGroup {
            target: mixamorig_Neck
            property: "rotation"
            keyframeSource: "animations/mixamorig_Neck_rotation_thankYou.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightArm_rotation_thankYou.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightFoot
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightFoot_rotation_thankYou.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightForeArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightForeArm_rotation_thankYou.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHand
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHand_rotation_thankYou.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex1_rotation_thankYou.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex2_rotation_thankYou.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex3_rotation_thankYou.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex4_rotation_thankYou.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle1_rotation_thankYou.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle2_rotation_thankYou.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle3_rotation_thankYou.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle4_rotation_thankYou.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky1_rotation_thankYou.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky2_rotation_thankYou.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky3_rotation_thankYou.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky4_rotation_thankYou.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing1_rotation_thankYou.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing2_rotation_thankYou.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing3_rotation_thankYou.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing4_rotation_thankYou.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb1_rotation_thankYou.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb2_rotation_thankYou.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb3_rotation_thankYou.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb4_rotation_thankYou.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightLeg_rotation_thankYou.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightShoulder
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightShoulder_rotation_thankYou.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightToe_End
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightToe_End_rotation_thankYou.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightToeBase
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightToeBase_rotation_thankYou.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightUpLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightUpLeg_rotation_thankYou.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine1
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine1_rotation_thankYou.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine2
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine2_rotation_thankYou.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine_rotation_thankYou.qad"
        }
    }
    TimelineAnimation {
        id: thank_you_timeline_anim
        duration: 1900 / node.tempo
        from: 0
        to: 1900
        running: false
        loops: 1
        onFinished: if (node.currentAction === "thank_you") node.currentAction = "idle"
    }
    TimelineAnimationNode { id: clip_thank_you_timeline; timeline: thank_you_timeline; animation: thank_you_timeline_anim }
    Timeline {
        id: stretch_timeline
        objectName: "stretch"
        property real framesPerSecond: 1000
        startFrame: 0
        endFrame: 2700
        currentFrame: 0
        enabled: false  // sampled by the blend tree below instead
        KeyframeGroup {
            target: mixamorig_Head
            property: "rotation"
            keyframeSource: "animations/mixamorig_Head_rotation_stretch.qad"
        }
        KeyframeGroup {
            target: mixamorig_HeadTop_End
            property: "rotation"
            keyframeSource: "animations/mixamorig_HeadTop_End_rotation_stretch.qad"
        }
        KeyframeGroup {
            target: mixamorig_Hips
            property: "position"
            keyframeSource: "animations/mixamorig_Hips_position_stretch.qad"
        }
        KeyframeGroup {
            target: mixamorig_Hips
            property: "rotation"
            keyframeSource: "animations/mixamorig_Hips_rotation_stretch.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftArm_rotation_stretch.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftFoot
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftFoot_rotation_stretch.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftForeArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftForeArm_rotation_stretch.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHand
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHand_rotation_stretch.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex1_rotation_stretch.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex2_rotation_stretch.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex3_rotation_stretch.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex4_rotation_stretch.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle1_rotation_stretch.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle2_rotation_stretch.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle3_rotation_stretch.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle4_rotation_stretch.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky1_rotation_stretch.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky2_rotation_stretch.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky3_rotation_stretch.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky4_rotation_stretch.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing1_rotation_stretch.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing2_rotation_stretch.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing3_rotation_stretch.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing4_rotation_stretch.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb1_rotation_stretch.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb2_rotation_stretch.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb3_rotation_stretch.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb4_rotation_stretch.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftLeg_rotation_stretch.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftShoulder
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftShoulder_rotation_stretch.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftToe_End
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftToe_End_rotation_stretch.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftToeBase
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftToeBase_rotation_stretch.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftUpLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftUpLeg_rotation_stretch.qad"
        }
        KeyframeGroup {
            target: mixamorig_Neck
            property: "rotation"
            keyframeSource: "animations/mixamorig_Neck_rotation_stretch.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightArm_rotation_stretch.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightFoot
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightFoot_rotation_stretch.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightForeArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightForeArm_rotation_stretch.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHand
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHand_rotation_stretch.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex1_rotation_stretch.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex2_rotation_stretch.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex3_rotation_stretch.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex4_rotation_stretch.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle1_rotation_stretch.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle2_rotation_stretch.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle3_rotation_stretch.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle4_rotation_stretch.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky1_rotation_stretch.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky2_rotation_stretch.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky3_rotation_stretch.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky4_rotation_stretch.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing1_rotation_stretch.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing2_rotation_stretch.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing3_rotation_stretch.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing4_rotation_stretch.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb1_rotation_stretch.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb2_rotation_stretch.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb3_rotation_stretch.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb4_rotation_stretch.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightLeg_rotation_stretch.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightShoulder
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightShoulder_rotation_stretch.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightToe_End
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightToe_End_rotation_stretch.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightToeBase
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightToeBase_rotation_stretch.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightUpLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightUpLeg_rotation_stretch.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine1
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine1_rotation_stretch.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine2
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine2_rotation_stretch.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine_rotation_stretch.qad"
        }
    }
    TimelineAnimation {
        id: stretch_timeline_anim
        duration: 2700 / node.tempo
        from: 0
        to: 2700
        running: false
        loops: 1
        onFinished: if (node.currentAction === "stretch") node.currentAction = "idle"
    }
    TimelineAnimationNode { id: clip_stretch_timeline; timeline: stretch_timeline; animation: stretch_timeline_anim }
    Timeline {
        id: shrug_timeline
        objectName: "shrug"
        property real framesPerSecond: 1000
        startFrame: 0
        endFrame: 1400
        currentFrame: 0
        enabled: false  // sampled by the blend tree below instead
        KeyframeGroup {
            target: mixamorig_Head
            property: "rotation"
            keyframeSource: "animations/mixamorig_Head_rotation_shrug.qad"
        }
        KeyframeGroup {
            target: mixamorig_HeadTop_End
            property: "rotation"
            keyframeSource: "animations/mixamorig_HeadTop_End_rotation_shrug.qad"
        }
        KeyframeGroup {
            target: mixamorig_Hips
            property: "position"
            keyframeSource: "animations/mixamorig_Hips_position_shrug.qad"
        }
        KeyframeGroup {
            target: mixamorig_Hips
            property: "rotation"
            keyframeSource: "animations/mixamorig_Hips_rotation_shrug.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftArm_rotation_shrug.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftFoot
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftFoot_rotation_shrug.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftForeArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftForeArm_rotation_shrug.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHand
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHand_rotation_shrug.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex1_rotation_shrug.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex2_rotation_shrug.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex3_rotation_shrug.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex4_rotation_shrug.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle1_rotation_shrug.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle2_rotation_shrug.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle3_rotation_shrug.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle4_rotation_shrug.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky1_rotation_shrug.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky2_rotation_shrug.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky3_rotation_shrug.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky4_rotation_shrug.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing1_rotation_shrug.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing2_rotation_shrug.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing3_rotation_shrug.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing4_rotation_shrug.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb1_rotation_shrug.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb2_rotation_shrug.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb3_rotation_shrug.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb4_rotation_shrug.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftLeg_rotation_shrug.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftShoulder
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftShoulder_rotation_shrug.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftToe_End
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftToe_End_rotation_shrug.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftToeBase
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftToeBase_rotation_shrug.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftUpLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftUpLeg_rotation_shrug.qad"
        }
        KeyframeGroup {
            target: mixamorig_Neck
            property: "rotation"
            keyframeSource: "animations/mixamorig_Neck_rotation_shrug.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightArm_rotation_shrug.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightFoot
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightFoot_rotation_shrug.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightForeArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightForeArm_rotation_shrug.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHand
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHand_rotation_shrug.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex1_rotation_shrug.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex2_rotation_shrug.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex3_rotation_shrug.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex4_rotation_shrug.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle1_rotation_shrug.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle2_rotation_shrug.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle3_rotation_shrug.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle4_rotation_shrug.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky1_rotation_shrug.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky2_rotation_shrug.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky3_rotation_shrug.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky4_rotation_shrug.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing1_rotation_shrug.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing2_rotation_shrug.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing3_rotation_shrug.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing4_rotation_shrug.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb1_rotation_shrug.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb2_rotation_shrug.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb3_rotation_shrug.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb4_rotation_shrug.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightLeg_rotation_shrug.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightShoulder
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightShoulder_rotation_shrug.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightToe_End
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightToe_End_rotation_shrug.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightToeBase
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightToeBase_rotation_shrug.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightUpLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightUpLeg_rotation_shrug.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine1
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine1_rotation_shrug.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine2
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine2_rotation_shrug.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine_rotation_shrug.qad"
        }
    }
    TimelineAnimation {
        id: shrug_timeline_anim
        duration: 1500 / node.tempo
        from: 0
        to: 1400
        running: false
        loops: 1
        easing.type: Easing.OutCubic
        onFinished: if (node.currentAction === "shrug") node.currentAction = "idle"
    }
    TimelineAnimationNode { id: clip_shrug_timeline; timeline: shrug_timeline; animation: shrug_timeline_anim }
    Timeline {
        id: proud_timeline
        objectName: "proud"
        property real framesPerSecond: 1000
        startFrame: 0
        endFrame: 700
        currentFrame: 0
        enabled: false  // sampled by the blend tree below instead
        KeyframeGroup {
            target: mixamorig_Head
            property: "rotation"
            keyframeSource: "animations/mixamorig_Head_rotation_proud.qad"
        }
        KeyframeGroup {
            target: mixamorig_HeadTop_End
            property: "rotation"
            keyframeSource: "animations/mixamorig_HeadTop_End_rotation_proud.qad"
        }
        KeyframeGroup {
            target: mixamorig_Hips
            property: "position"
            keyframeSource: "animations/mixamorig_Hips_position_proud.qad"
        }
        KeyframeGroup {
            target: mixamorig_Hips
            property: "rotation"
            keyframeSource: "animations/mixamorig_Hips_rotation_proud.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftArm_rotation_proud.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftFoot
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftFoot_rotation_proud.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftForeArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftForeArm_rotation_proud.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHand
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHand_rotation_proud.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex1_rotation_proud.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex2_rotation_proud.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex3_rotation_proud.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex4_rotation_proud.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle1_rotation_proud.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle2_rotation_proud.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle3_rotation_proud.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle4_rotation_proud.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky1_rotation_proud.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky2_rotation_proud.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky3_rotation_proud.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky4_rotation_proud.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing1_rotation_proud.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing2_rotation_proud.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing3_rotation_proud.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing4_rotation_proud.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb1_rotation_proud.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb2_rotation_proud.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb3_rotation_proud.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb4_rotation_proud.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftLeg_rotation_proud.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftShoulder
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftShoulder_rotation_proud.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftToe_End
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftToe_End_rotation_proud.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftToeBase
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftToeBase_rotation_proud.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftUpLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftUpLeg_rotation_proud.qad"
        }
        KeyframeGroup {
            target: mixamorig_Neck
            property: "rotation"
            keyframeSource: "animations/mixamorig_Neck_rotation_proud.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightArm_rotation_proud.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightFoot
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightFoot_rotation_proud.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightForeArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightForeArm_rotation_proud.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHand
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHand_rotation_proud.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex1_rotation_proud.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex2_rotation_proud.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex3_rotation_proud.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex4_rotation_proud.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle1_rotation_proud.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle2_rotation_proud.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle3_rotation_proud.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle4_rotation_proud.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky1_rotation_proud.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky2_rotation_proud.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky3_rotation_proud.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky4_rotation_proud.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing1_rotation_proud.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing2_rotation_proud.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing3_rotation_proud.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing4_rotation_proud.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb1_rotation_proud.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb2_rotation_proud.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb3_rotation_proud.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb4_rotation_proud.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightLeg_rotation_proud.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightShoulder
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightShoulder_rotation_proud.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightToe_End
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightToe_End_rotation_proud.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightToeBase
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightToeBase_rotation_proud.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightUpLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightUpLeg_rotation_proud.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine1
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine1_rotation_proud.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine2
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine2_rotation_proud.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine_rotation_proud.qad"
        }
    }
    TimelineAnimation {
        id: proud_timeline_anim
        duration: 1500 / node.tempo
        from: 0
        to: 700
        running: false
        loops: 1
        easing.type: Easing.OutCubic
    }
    TimelineAnimationNode { id: clip_proud_timeline; timeline: proud_timeline; animation: proud_timeline_anim }
    Timeline {
        id: sulk_timeline
        objectName: "sulk"
        property real framesPerSecond: 1000
        startFrame: 0
        endFrame: 800
        currentFrame: 0
        enabled: false  // sampled by the blend tree below instead
        KeyframeGroup {
            target: mixamorig_Head
            property: "rotation"
            keyframeSource: "animations/mixamorig_Head_rotation_sulk.qad"
        }
        KeyframeGroup {
            target: mixamorig_HeadTop_End
            property: "rotation"
            keyframeSource: "animations/mixamorig_HeadTop_End_rotation_sulk.qad"
        }
        KeyframeGroup {
            target: mixamorig_Hips
            property: "position"
            keyframeSource: "animations/mixamorig_Hips_position_sulk.qad"
        }
        KeyframeGroup {
            target: mixamorig_Hips
            property: "rotation"
            keyframeSource: "animations/mixamorig_Hips_rotation_sulk.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftArm_rotation_sulk.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftFoot
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftFoot_rotation_sulk.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftForeArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftForeArm_rotation_sulk.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHand
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHand_rotation_sulk.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex1_rotation_sulk.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex2_rotation_sulk.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex3_rotation_sulk.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex4_rotation_sulk.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle1_rotation_sulk.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle2_rotation_sulk.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle3_rotation_sulk.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle4_rotation_sulk.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky1_rotation_sulk.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky2_rotation_sulk.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky3_rotation_sulk.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky4_rotation_sulk.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing1_rotation_sulk.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing2_rotation_sulk.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing3_rotation_sulk.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing4_rotation_sulk.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb1_rotation_sulk.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb2_rotation_sulk.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb3_rotation_sulk.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb4_rotation_sulk.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftLeg_rotation_sulk.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftShoulder
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftShoulder_rotation_sulk.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftToe_End
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftToe_End_rotation_sulk.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftToeBase
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftToeBase_rotation_sulk.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftUpLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftUpLeg_rotation_sulk.qad"
        }
        KeyframeGroup {
            target: mixamorig_Neck
            property: "rotation"
            keyframeSource: "animations/mixamorig_Neck_rotation_sulk.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightArm_rotation_sulk.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightFoot
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightFoot_rotation_sulk.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightForeArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightForeArm_rotation_sulk.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHand
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHand_rotation_sulk.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex1_rotation_sulk.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex2_rotation_sulk.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex3_rotation_sulk.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex4_rotation_sulk.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle1_rotation_sulk.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle2_rotation_sulk.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle3_rotation_sulk.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle4_rotation_sulk.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky1_rotation_sulk.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky2_rotation_sulk.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky3_rotation_sulk.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky4_rotation_sulk.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing1_rotation_sulk.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing2_rotation_sulk.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing3_rotation_sulk.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing4_rotation_sulk.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb1_rotation_sulk.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb2_rotation_sulk.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb3_rotation_sulk.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb4_rotation_sulk.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightLeg_rotation_sulk.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightShoulder
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightShoulder_rotation_sulk.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightToe_End
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightToe_End_rotation_sulk.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightToeBase
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightToeBase_rotation_sulk.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightUpLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightUpLeg_rotation_sulk.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine1
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine1_rotation_sulk.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine2
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine2_rotation_sulk.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine_rotation_sulk.qad"
        }
    }
    TimelineAnimation {
        id: sulk_timeline_anim
        duration: 1500 / node.tempo
        from: 0
        to: 800
        running: false
        loops: 1
        easing.type: Easing.OutCubic
    }
    TimelineAnimationNode { id: clip_sulk_timeline; timeline: sulk_timeline; animation: sulk_timeline_anim }
    Timeline {
        id: tilt_head_timeline
        objectName: "tilt_head"
        property real framesPerSecond: 1000
        startFrame: 0
        endFrame: 1600
        currentFrame: 0
        enabled: false  // sampled by the blend tree below instead
        KeyframeGroup {
            target: mixamorig_Head
            property: "rotation"
            keyframeSource: "animations/mixamorig_Head_rotation_tiltHead.qad"
        }
        KeyframeGroup {
            target: mixamorig_HeadTop_End
            property: "rotation"
            keyframeSource: "animations/mixamorig_HeadTop_End_rotation_tiltHead.qad"
        }
        KeyframeGroup {
            target: mixamorig_Hips
            property: "position"
            keyframeSource: "animations/mixamorig_Hips_position_tiltHead.qad"
        }
        KeyframeGroup {
            target: mixamorig_Hips
            property: "rotation"
            keyframeSource: "animations/mixamorig_Hips_rotation_tiltHead.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftArm_rotation_tiltHead.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftFoot
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftFoot_rotation_tiltHead.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftForeArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftForeArm_rotation_tiltHead.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHand
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHand_rotation_tiltHead.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex1_rotation_tiltHead.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex2_rotation_tiltHead.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex3_rotation_tiltHead.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex4_rotation_tiltHead.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle1_rotation_tiltHead.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle2_rotation_tiltHead.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle3_rotation_tiltHead.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle4_rotation_tiltHead.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky1_rotation_tiltHead.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky2_rotation_tiltHead.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky3_rotation_tiltHead.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky4_rotation_tiltHead.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing1_rotation_tiltHead.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing2_rotation_tiltHead.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing3_rotation_tiltHead.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing4_rotation_tiltHead.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb1_rotation_tiltHead.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb2_rotation_tiltHead.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb3_rotation_tiltHead.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb4_rotation_tiltHead.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftLeg_rotation_tiltHead.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftShoulder
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftShoulder_rotation_tiltHead.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftToe_End
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftToe_End_rotation_tiltHead.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftToeBase
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftToeBase_rotation_tiltHead.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftUpLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftUpLeg_rotation_tiltHead.qad"
        }
        KeyframeGroup {
            target: mixamorig_Neck
            property: "rotation"
            keyframeSource: "animations/mixamorig_Neck_rotation_tiltHead.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightArm_rotation_tiltHead.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightFoot
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightFoot_rotation_tiltHead.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightForeArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightForeArm_rotation_tiltHead.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHand
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHand_rotation_tiltHead.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex1_rotation_tiltHead.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex2_rotation_tiltHead.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex3_rotation_tiltHead.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex4_rotation_tiltHead.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle1_rotation_tiltHead.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle2_rotation_tiltHead.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle3_rotation_tiltHead.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle4_rotation_tiltHead.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky1_rotation_tiltHead.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky2_rotation_tiltHead.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky3_rotation_tiltHead.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky4_rotation_tiltHead.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing1_rotation_tiltHead.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing2_rotation_tiltHead.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing3_rotation_tiltHead.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing4_rotation_tiltHead.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb1_rotation_tiltHead.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb2_rotation_tiltHead.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb3_rotation_tiltHead.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb4_rotation_tiltHead.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightLeg_rotation_tiltHead.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightShoulder
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightShoulder_rotation_tiltHead.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightToe_End
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightToe_End_rotation_tiltHead.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightToeBase
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightToeBase_rotation_tiltHead.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightUpLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightUpLeg_rotation_tiltHead.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine1
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine1_rotation_tiltHead.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine2
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine2_rotation_tiltHead.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine_rotation_tiltHead.qad"
        }
    }
    TimelineAnimation {
        id: tilt_head_timeline_anim
        duration: 1600 / node.tempo
        from: 0
        to: 1600
        running: false
        loops: 1
        onFinished: if (node.currentAction === "tilt_head" || node.currentAction === "tease") node.currentAction = "idle"
    }
    TimelineAnimationNode { id: clip_tilt_head_timeline; timeline: tilt_head_timeline; animation: tilt_head_timeline_anim }
    Timeline {
        id: celebrate_timeline
        objectName: "celebrate"
        property real framesPerSecond: 1000
        startFrame: 0
        endFrame: 1800
        currentFrame: 0
        enabled: false  // sampled by the blend tree below instead
        KeyframeGroup {
            target: mixamorig_Head
            property: "rotation"
            keyframeSource: "animations/mixamorig_Head_rotation_celebrate.qad"
        }
        KeyframeGroup {
            target: mixamorig_HeadTop_End
            property: "rotation"
            keyframeSource: "animations/mixamorig_HeadTop_End_rotation_celebrate.qad"
        }
        KeyframeGroup {
            target: mixamorig_Hips
            property: "position"
            keyframeSource: "animations/mixamorig_Hips_position_celebrate.qad"
        }
        KeyframeGroup {
            target: mixamorig_Hips
            property: "rotation"
            keyframeSource: "animations/mixamorig_Hips_rotation_celebrate.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftArm_rotation_celebrate.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftFoot
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftFoot_rotation_celebrate.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftForeArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftForeArm_rotation_celebrate.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHand
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHand_rotation_celebrate.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex1_rotation_celebrate.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex2_rotation_celebrate.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex3_rotation_celebrate.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex4_rotation_celebrate.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle1_rotation_celebrate.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle2_rotation_celebrate.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle3_rotation_celebrate.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle4_rotation_celebrate.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky1_rotation_celebrate.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky2_rotation_celebrate.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky3_rotation_celebrate.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky4_rotation_celebrate.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing1_rotation_celebrate.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing2_rotation_celebrate.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing3_rotation_celebrate.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing4_rotation_celebrate.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb1_rotation_celebrate.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb2_rotation_celebrate.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb3_rotation_celebrate.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb4_rotation_celebrate.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftLeg_rotation_celebrate.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftShoulder
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftShoulder_rotation_celebrate.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftToe_End
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftToe_End_rotation_celebrate.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftToeBase
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftToeBase_rotation_celebrate.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftUpLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftUpLeg_rotation_celebrate.qad"
        }
        KeyframeGroup {
            target: mixamorig_Neck
            property: "rotation"
            keyframeSource: "animations/mixamorig_Neck_rotation_celebrate.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightArm_rotation_celebrate.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightFoot
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightFoot_rotation_celebrate.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightForeArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightForeArm_rotation_celebrate.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHand
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHand_rotation_celebrate.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex1_rotation_celebrate.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex2_rotation_celebrate.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex3_rotation_celebrate.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex4_rotation_celebrate.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle1_rotation_celebrate.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle2_rotation_celebrate.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle3_rotation_celebrate.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle4_rotation_celebrate.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky1_rotation_celebrate.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky2_rotation_celebrate.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky3_rotation_celebrate.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky4_rotation_celebrate.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing1_rotation_celebrate.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing2_rotation_celebrate.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing3_rotation_celebrate.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing4_rotation_celebrate.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb1_rotation_celebrate.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb2_rotation_celebrate.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb3_rotation_celebrate.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb4_rotation_celebrate.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightLeg_rotation_celebrate.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightShoulder
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightShoulder_rotation_celebrate.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightToe_End
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightToe_End_rotation_celebrate.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightToeBase
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightToeBase_rotation_celebrate.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightUpLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightUpLeg_rotation_celebrate.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine1
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine1_rotation_celebrate.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine2
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine2_rotation_celebrate.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine_rotation_celebrate.qad"
        }
    }
    TimelineAnimation {
        id: celebrate_timeline_anim
        duration: 1800 / node.tempo
        from: 0
        to: 1800
        running: false
        loops: 1
        onFinished: if (node.currentAction === "celebrate") node.currentAction = "idle"
    }
    TimelineAnimationNode { id: clip_celebrate_timeline; timeline: celebrate_timeline; animation: celebrate_timeline_anim }
    Timeline {
        id: thoughtful_timeline
        objectName: "thoughtful"
        property real framesPerSecond: 1000
        startFrame: 0
        endFrame: 700
        currentFrame: 0
        enabled: false  // sampled by the blend tree below instead
        KeyframeGroup {
            target: mixamorig_Head
            property: "rotation"
            keyframeSource: "animations/mixamorig_Head_rotation_thoughtful.qad"
        }
        KeyframeGroup {
            target: mixamorig_HeadTop_End
            property: "rotation"
            keyframeSource: "animations/mixamorig_HeadTop_End_rotation_thoughtful.qad"
        }
        KeyframeGroup {
            target: mixamorig_Hips
            property: "position"
            keyframeSource: "animations/mixamorig_Hips_position_thoughtful.qad"
        }
        KeyframeGroup {
            target: mixamorig_Hips
            property: "rotation"
            keyframeSource: "animations/mixamorig_Hips_rotation_thoughtful.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftArm_rotation_thoughtful.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftFoot
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftFoot_rotation_thoughtful.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftForeArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftForeArm_rotation_thoughtful.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHand
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHand_rotation_thoughtful.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex1_rotation_thoughtful.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex2_rotation_thoughtful.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex3_rotation_thoughtful.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex4_rotation_thoughtful.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle1_rotation_thoughtful.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle2_rotation_thoughtful.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle3_rotation_thoughtful.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle4_rotation_thoughtful.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky1_rotation_thoughtful.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky2_rotation_thoughtful.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky3_rotation_thoughtful.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky4_rotation_thoughtful.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing1_rotation_thoughtful.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing2_rotation_thoughtful.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing3_rotation_thoughtful.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing4_rotation_thoughtful.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb1_rotation_thoughtful.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb2_rotation_thoughtful.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb3_rotation_thoughtful.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb4_rotation_thoughtful.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftLeg_rotation_thoughtful.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftShoulder
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftShoulder_rotation_thoughtful.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftToe_End
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftToe_End_rotation_thoughtful.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftToeBase
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftToeBase_rotation_thoughtful.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftUpLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftUpLeg_rotation_thoughtful.qad"
        }
        KeyframeGroup {
            target: mixamorig_Neck
            property: "rotation"
            keyframeSource: "animations/mixamorig_Neck_rotation_thoughtful.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightArm_rotation_thoughtful.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightFoot
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightFoot_rotation_thoughtful.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightForeArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightForeArm_rotation_thoughtful.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHand
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHand_rotation_thoughtful.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex1_rotation_thoughtful.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex2_rotation_thoughtful.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex3_rotation_thoughtful.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex4_rotation_thoughtful.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle1_rotation_thoughtful.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle2_rotation_thoughtful.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle3_rotation_thoughtful.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle4_rotation_thoughtful.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky1_rotation_thoughtful.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky2_rotation_thoughtful.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky3_rotation_thoughtful.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky4_rotation_thoughtful.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing1_rotation_thoughtful.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing2_rotation_thoughtful.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing3_rotation_thoughtful.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing4_rotation_thoughtful.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb1_rotation_thoughtful.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb2_rotation_thoughtful.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb3_rotation_thoughtful.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb4_rotation_thoughtful.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightLeg_rotation_thoughtful.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightShoulder
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightShoulder_rotation_thoughtful.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightToe_End
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightToe_End_rotation_thoughtful.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightToeBase
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightToeBase_rotation_thoughtful.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightUpLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightUpLeg_rotation_thoughtful.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine1
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine1_rotation_thoughtful.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine2
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine2_rotation_thoughtful.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine_rotation_thoughtful.qad"
        }
    }
    TimelineAnimation {
        id: thoughtful_timeline_anim
        duration: 1500 / node.tempo
        from: 0
        to: 700
        running: false
        loops: 1
        easing.type: Easing.OutCubic
    }
    TimelineAnimationNode { id: clip_thoughtful_timeline; timeline: thoughtful_timeline; animation: thoughtful_timeline_anim }
    Timeline {
        id: talk_timeline
        objectName: "talk"
        property real framesPerSecond: 1000
        startFrame: 0
        endFrame: 1950
        currentFrame: 0
        enabled: false  // sampled by the blend tree below instead
        KeyframeGroup {
            target: mixamorig_Head
            property: "rotation"
            keyframeSource: "animations/mixamorig_Head_rotation_talk.qad"
        }
        KeyframeGroup {
            target: mixamorig_HeadTop_End
            property: "rotation"
            keyframeSource: "animations/mixamorig_HeadTop_End_rotation_talk.qad"
        }
        KeyframeGroup {
            target: mixamorig_Hips
            property: "position"
            keyframeSource: "animations/mixamorig_Hips_position_talk.qad"
        }
        KeyframeGroup {
            target: mixamorig_Hips
            property: "rotation"
            keyframeSource: "animations/mixamorig_Hips_rotation_talk.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftArm_rotation_talk.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftFoot
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftFoot_rotation_talk.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftForeArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftForeArm_rotation_talk.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHand
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHand_rotation_talk.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex1_rotation_talk.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex2_rotation_talk.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex3_rotation_talk.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex4_rotation_talk.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle1_rotation_talk.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle2_rotation_talk.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle3_rotation_talk.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle4_rotation_talk.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky1_rotation_talk.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky2_rotation_talk.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky3_rotation_talk.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky4_rotation_talk.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing1_rotation_talk.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing2_rotation_talk.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing3_rotation_talk.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing4_rotation_talk.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb1_rotation_talk.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb2_rotation_talk.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb3_rotation_talk.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb4_rotation_talk.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftLeg_rotation_talk.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftShoulder
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftShoulder_rotation_talk.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftToe_End
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftToe_End_rotation_talk.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftToeBase
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftToeBase_rotation_talk.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftUpLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftUpLeg_rotation_talk.qad"
        }
        KeyframeGroup {
            target: mixamorig_Neck
            property: "rotation"
            keyframeSource: "animations/mixamorig_Neck_rotation_talk.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightArm_rotation_talk.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightFoot
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightFoot_rotation_talk.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightForeArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightForeArm_rotation_talk.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHand
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHand_rotation_talk.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex1_rotation_talk.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex2_rotation_talk.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex3_rotation_talk.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex4_rotation_talk.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle1_rotation_talk.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle2_rotation_talk.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle3_rotation_talk.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle4_rotation_talk.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky1_rotation_talk.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky2_rotation_talk.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky3_rotation_talk.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky4_rotation_talk.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing1_rotation_talk.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing2_rotation_talk.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing3_rotation_talk.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing4_rotation_talk.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb1_rotation_talk.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb2_rotation_talk.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb3_rotation_talk.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb4_rotation_talk.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightLeg_rotation_talk.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightShoulder
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightShoulder_rotation_talk.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightToe_End
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightToe_End_rotation_talk.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightToeBase
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightToeBase_rotation_talk.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightUpLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightUpLeg_rotation_talk.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine1
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine1_rotation_talk.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine2
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine2_rotation_talk.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine_rotation_talk.qad"
        }
    }
    TimelineAnimation {
        id: talk_timeline_anim
        duration: 1950 / node.tempo
        from: 0
        to: 1950
        running: false
        loops: 1
        onFinished: if (node.currentAction === "talk") node.currentAction = "idle"
    }
    TimelineAnimationNode { id: clip_talk_timeline; timeline: talk_timeline; animation: talk_timeline_anim }
    Timeline {
        id: apology_timeline
        objectName: "apology"
        property real framesPerSecond: 1000
        startFrame: 0
        endFrame: 1900
        currentFrame: 0
        enabled: false  // sampled by the blend tree below instead
        KeyframeGroup {
            target: mixamorig_Head
            property: "rotation"
            keyframeSource: "animations/mixamorig_Head_rotation_apology.qad"
        }
        KeyframeGroup {
            target: mixamorig_HeadTop_End
            property: "rotation"
            keyframeSource: "animations/mixamorig_HeadTop_End_rotation_apology.qad"
        }
        KeyframeGroup {
            target: mixamorig_Hips
            property: "position"
            keyframeSource: "animations/mixamorig_Hips_position_apology.qad"
        }
        KeyframeGroup {
            target: mixamorig_Hips
            property: "rotation"
            keyframeSource: "animations/mixamorig_Hips_rotation_apology.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftArm_rotation_apology.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftFoot
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftFoot_rotation_apology.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftForeArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftForeArm_rotation_apology.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHand
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHand_rotation_apology.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex1_rotation_apology.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex2_rotation_apology.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex3_rotation_apology.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex4_rotation_apology.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle1_rotation_apology.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle2_rotation_apology.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle3_rotation_apology.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle4_rotation_apology.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky1_rotation_apology.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky2_rotation_apology.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky3_rotation_apology.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky4_rotation_apology.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing1_rotation_apology.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing2_rotation_apology.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing3_rotation_apology.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing4_rotation_apology.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb1_rotation_apology.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb2_rotation_apology.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb3_rotation_apology.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb4_rotation_apology.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftLeg_rotation_apology.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftShoulder
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftShoulder_rotation_apology.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftToe_End
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftToe_End_rotation_apology.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftToeBase
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftToeBase_rotation_apology.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftUpLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftUpLeg_rotation_apology.qad"
        }
        KeyframeGroup {
            target: mixamorig_Neck
            property: "rotation"
            keyframeSource: "animations/mixamorig_Neck_rotation_apology.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightArm_rotation_apology.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightFoot
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightFoot_rotation_apology.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightForeArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightForeArm_rotation_apology.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHand
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHand_rotation_apology.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex1_rotation_apology.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex2_rotation_apology.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex3_rotation_apology.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex4_rotation_apology.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle1_rotation_apology.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle2_rotation_apology.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle3_rotation_apology.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle4_rotation_apology.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky1_rotation_apology.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky2_rotation_apology.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky3_rotation_apology.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky4_rotation_apology.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing1_rotation_apology.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing2_rotation_apology.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing3_rotation_apology.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing4_rotation_apology.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb1_rotation_apology.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb2_rotation_apology.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb3_rotation_apology.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb4_rotation_apology.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightLeg_rotation_apology.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightShoulder
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightShoulder_rotation_apology.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightToe_End
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightToe_End_rotation_apology.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightToeBase
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightToeBase_rotation_apology.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightUpLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightUpLeg_rotation_apology.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine1
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine1_rotation_apology.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine2
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine2_rotation_apology.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine_rotation_apology.qad"
        }
    }
    TimelineAnimation {
        id: apology_timeline_anim
        duration: 1900 / node.tempo
        from: 0
        to: 1900
        running: false
        loops: 1
        onFinished: if (node.currentAction === "apology") node.currentAction = "idle"
    }
    TimelineAnimationNode { id: clip_apology_timeline; timeline: apology_timeline; animation: apology_timeline_anim }
    Timeline {
        id: jump_timeline
        objectName: "jump"
        property real framesPerSecond: 1000
        startFrame: 0
        endFrame: 1300
        currentFrame: 0
        enabled: false  // sampled by the blend tree below instead
        KeyframeGroup {
            target: mixamorig_Head
            property: "rotation"
            keyframeSource: "animations/mixamorig_Head_rotation_jump.qad"
        }
        KeyframeGroup {
            target: mixamorig_HeadTop_End
            property: "rotation"
            keyframeSource: "animations/mixamorig_HeadTop_End_rotation_jump.qad"
        }
        KeyframeGroup {
            target: mixamorig_Hips
            property: "position"
            keyframeSource: "animations/mixamorig_Hips_position_jump.qad"
        }
        KeyframeGroup {
            target: mixamorig_Hips
            property: "rotation"
            keyframeSource: "animations/mixamorig_Hips_rotation_jump.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftArm_rotation_jump.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftFoot
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftFoot_rotation_jump.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftForeArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftForeArm_rotation_jump.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHand
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHand_rotation_jump.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex1_rotation_jump.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex2_rotation_jump.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex3_rotation_jump.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex4_rotation_jump.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle1_rotation_jump.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle2_rotation_jump.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle3_rotation_jump.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle4_rotation_jump.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky1_rotation_jump.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky2_rotation_jump.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky3_rotation_jump.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky4_rotation_jump.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing1_rotation_jump.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing2_rotation_jump.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing3_rotation_jump.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing4_rotation_jump.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb1_rotation_jump.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb2_rotation_jump.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb3_rotation_jump.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb4_rotation_jump.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftLeg_rotation_jump.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftShoulder
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftShoulder_rotation_jump.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftToe_End
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftToe_End_rotation_jump.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftToeBase
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftToeBase_rotation_jump.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftUpLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftUpLeg_rotation_jump.qad"
        }
        KeyframeGroup {
            target: mixamorig_Neck
            property: "rotation"
            keyframeSource: "animations/mixamorig_Neck_rotation_jump.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightArm_rotation_jump.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightFoot
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightFoot_rotation_jump.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightForeArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightForeArm_rotation_jump.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHand
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHand_rotation_jump.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex1_rotation_jump.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex2_rotation_jump.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex3_rotation_jump.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex4_rotation_jump.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle1_rotation_jump.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle2_rotation_jump.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle3_rotation_jump.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle4_rotation_jump.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky1_rotation_jump.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky2_rotation_jump.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky3_rotation_jump.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky4_rotation_jump.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing1_rotation_jump.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing2_rotation_jump.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing3_rotation_jump.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing4_rotation_jump.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb1_rotation_jump.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb2_rotation_jump.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb3_rotation_jump.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb4_rotation_jump.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightLeg_rotation_jump.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightShoulder
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightShoulder_rotation_jump.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightToe_End
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightToe_End_rotation_jump.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightToeBase
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightToeBase_rotation_jump.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightUpLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightUpLeg_rotation_jump.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine1
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine1_rotation_jump.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine2
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine2_rotation_jump.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine_rotation_jump.qad"
        }
    }
    TimelineAnimation {
        id: jump_timeline_anim
        duration: 1500 / node.tempo
        from: 0
        to: 1300
        running: false
        loops: 1
        easing.type: Easing.OutCubic
        onFinished: if (node.currentAction === "jump" || node.currentAction === "bounce") node.currentAction = "idle"
    }
    TimelineAnimationNode { id: clip_jump_timeline; timeline: jump_timeline; animation: jump_timeline_anim }
    Timeline {
        id: walk_start_timeline
        objectName: "walk_start"
        property real framesPerSecond: 1000
        startFrame: 0
        endFrame: 300
        currentFrame: 0
        enabled: false  // sampled by the blend tree below instead
        KeyframeGroup {
            target: mixamorig_Head
            property: "rotation"
            keyframeSource: "animations/mixamorig_Head_rotation_walkStart.qad"
        }
        KeyframeGroup {
            target: mixamorig_HeadTop_End
            property: "rotation"
            keyframeSource: "animations/mixamorig_HeadTop_End_rotation_walkStart.qad"
        }
        KeyframeGroup {
            target: mixamorig_Hips
            property: "position"
            keyframeSource: "animations/mixamorig_Hips_position_walkStart.qad"
        }
        KeyframeGroup {
            target: mixamorig_Hips
            property: "rotation"
            keyframeSource: "animations/mixamorig_Hips_rotation_walkStart.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftArm_rotation_walkStart.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftFoot
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftFoot_rotation_walkStart.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftForeArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftForeArm_rotation_walkStart.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHand
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHand_rotation_walkStart.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex1_rotation_walkStart.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex2_rotation_walkStart.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex3_rotation_walkStart.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex4_rotation_walkStart.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle1_rotation_walkStart.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle2_rotation_walkStart.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle3_rotation_walkStart.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle4_rotation_walkStart.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky1_rotation_walkStart.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky2_rotation_walkStart.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky3_rotation_walkStart.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky4_rotation_walkStart.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing1_rotation_walkStart.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing2_rotation_walkStart.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing3_rotation_walkStart.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing4_rotation_walkStart.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb1_rotation_walkStart.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb2_rotation_walkStart.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb3_rotation_walkStart.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb4_rotation_walkStart.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftLeg_rotation_walkStart.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftShoulder
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftShoulder_rotation_walkStart.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftToe_End
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftToe_End_rotation_walkStart.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftToeBase
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftToeBase_rotation_walkStart.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftUpLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftUpLeg_rotation_walkStart.qad"
        }
        KeyframeGroup {
            target: mixamorig_Neck
            property: "rotation"
            keyframeSource: "animations/mixamorig_Neck_rotation_walkStart.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightArm_rotation_walkStart.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightFoot
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightFoot_rotation_walkStart.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightForeArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightForeArm_rotation_walkStart.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHand
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHand_rotation_walkStart.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex1_rotation_walkStart.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex2_rotation_walkStart.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex3_rotation_walkStart.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex4_rotation_walkStart.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle1_rotation_walkStart.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle2_rotation_walkStart.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle3_rotation_walkStart.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle4_rotation_walkStart.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky1_rotation_walkStart.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky2_rotation_walkStart.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky3_rotation_walkStart.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky4_rotation_walkStart.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing1_rotation_walkStart.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing2_rotation_walkStart.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing3_rotation_walkStart.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing4_rotation_walkStart.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb1_rotation_walkStart.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb2_rotation_walkStart.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb3_rotation_walkStart.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb4_rotation_walkStart.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightLeg_rotation_walkStart.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightShoulder
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightShoulder_rotation_walkStart.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightToe_End
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightToe_End_rotation_walkStart.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightToeBase
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightToeBase_rotation_walkStart.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightUpLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightUpLeg_rotation_walkStart.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine1
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine1_rotation_walkStart.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine2
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine2_rotation_walkStart.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine_rotation_walkStart.qad"
        }
    }
    TimelineAnimation {
        id: walk_start_timeline_anim
        duration: 1500 / node.tempo
        from: 0
        to: 300
        running: false
        loops: 1
        easing.type: Easing.OutCubic
        onFinished: if (node.currentAction === "walk_start") node.currentAction = "idle"
    }
    TimelineAnimationNode { id: clip_walk_start_timeline; timeline: walk_start_timeline; animation: walk_start_timeline_anim }
    Timeline {
        id: walk_stop_timeline
        objectName: "walk_stop"
        property real framesPerSecond: 1000
        startFrame: 0
        endFrame: 700
        currentFrame: 0
        enabled: false  // sampled by the blend tree below instead
        KeyframeGroup {
            target: mixamorig_Head
            property: "rotation"
            keyframeSource: "animations/mixamorig_Head_rotation_walkStop.qad"
        }
        KeyframeGroup {
            target: mixamorig_HeadTop_End
            property: "rotation"
            keyframeSource: "animations/mixamorig_HeadTop_End_rotation_walkStop.qad"
        }
        KeyframeGroup {
            target: mixamorig_Hips
            property: "position"
            keyframeSource: "animations/mixamorig_Hips_position_walkStop.qad"
        }
        KeyframeGroup {
            target: mixamorig_Hips
            property: "rotation"
            keyframeSource: "animations/mixamorig_Hips_rotation_walkStop.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftArm_rotation_walkStop.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftFoot
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftFoot_rotation_walkStop.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftForeArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftForeArm_rotation_walkStop.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHand
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHand_rotation_walkStop.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex1_rotation_walkStop.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex2_rotation_walkStop.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex3_rotation_walkStop.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex4_rotation_walkStop.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle1_rotation_walkStop.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle2_rotation_walkStop.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle3_rotation_walkStop.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle4_rotation_walkStop.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky1_rotation_walkStop.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky2_rotation_walkStop.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky3_rotation_walkStop.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky4_rotation_walkStop.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing1_rotation_walkStop.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing2_rotation_walkStop.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing3_rotation_walkStop.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing4_rotation_walkStop.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb1_rotation_walkStop.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb2_rotation_walkStop.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb3_rotation_walkStop.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb4_rotation_walkStop.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftLeg_rotation_walkStop.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftShoulder
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftShoulder_rotation_walkStop.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftToe_End
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftToe_End_rotation_walkStop.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftToeBase
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftToeBase_rotation_walkStop.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftUpLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftUpLeg_rotation_walkStop.qad"
        }
        KeyframeGroup {
            target: mixamorig_Neck
            property: "rotation"
            keyframeSource: "animations/mixamorig_Neck_rotation_walkStop.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightArm_rotation_walkStop.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightFoot
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightFoot_rotation_walkStop.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightForeArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightForeArm_rotation_walkStop.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHand
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHand_rotation_walkStop.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex1_rotation_walkStop.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex2_rotation_walkStop.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex3_rotation_walkStop.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex4_rotation_walkStop.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle1_rotation_walkStop.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle2_rotation_walkStop.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle3_rotation_walkStop.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle4_rotation_walkStop.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky1_rotation_walkStop.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky2_rotation_walkStop.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky3_rotation_walkStop.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky4_rotation_walkStop.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing1_rotation_walkStop.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing2_rotation_walkStop.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing3_rotation_walkStop.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing4_rotation_walkStop.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb1_rotation_walkStop.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb2_rotation_walkStop.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb3_rotation_walkStop.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb4_rotation_walkStop.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightLeg_rotation_walkStop.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightShoulder
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightShoulder_rotation_walkStop.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightToe_End
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightToe_End_rotation_walkStop.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightToeBase
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightToeBase_rotation_walkStop.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightUpLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightUpLeg_rotation_walkStop.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine1
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine1_rotation_walkStop.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine2
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine2_rotation_walkStop.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine_rotation_walkStop.qad"
        }
    }
    TimelineAnimation {
        id: walk_stop_timeline_anim
        duration: 1500 / node.tempo
        from: 0
        to: 700
        running: false
        loops: 1
        easing.type: Easing.OutCubic
        onFinished: if (node.currentAction === "walk_stop") node.currentAction = "idle"
    }
    TimelineAnimationNode { id: clip_walk_stop_timeline; timeline: walk_stop_timeline; animation: walk_stop_timeline_anim }
    Timeline {
        id: happy_timeline
        objectName: "happy"
        property real framesPerSecond: 1000
        startFrame: 0
        endFrame: 1833
        currentFrame: 0
        enabled: false  // sampled by the blend tree below instead
        KeyframeGroup {
            target: mixamorig_Head
            property: "rotation"
            keyframeSource: "animations/mixamorig_Head_rotation_agree.qad"
        }
        KeyframeGroup {
            target: mixamorig_HeadTop_End
            property: "rotation"
            keyframeSource: "animations/mixamorig_HeadTop_End_rotation_agree.qad"
        }
        KeyframeGroup {
            target: mixamorig_Hips
            property: "position"
            keyframeSource: "animations/mixamorig_Hips_position_agree.qad"
        }
        KeyframeGroup {
            target: mixamorig_Hips
            property: "rotation"
            keyframeSource: "animations/mixamorig_Hips_rotation_agree.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftArm_rotation_agree.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftFoot
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftFoot_rotation_agree.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftForeArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftForeArm_rotation_agree.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHand
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHand_rotation_agree.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex1_rotation_agree.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex2_rotation_agree.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex3_rotation_agree.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex4_rotation_agree.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle1_rotation_agree.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle2_rotation_agree.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle3_rotation_agree.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle4_rotation_agree.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky1_rotation_agree.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky2_rotation_agree.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky3_rotation_agree.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky4_rotation_agree.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing1_rotation_agree.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing2_rotation_agree.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing3_rotation_agree.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing4_rotation_agree.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb1_rotation_agree.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb2_rotation_agree.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb3_rotation_agree.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb4_rotation_agree.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftLeg_rotation_agree.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftShoulder
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftShoulder_rotation_agree.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftToe_End
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftToe_End_rotation_agree.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftToeBase
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftToeBase_rotation_agree.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftUpLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftUpLeg_rotation_agree.qad"
        }
        KeyframeGroup {
            target: mixamorig_Neck
            property: "rotation"
            keyframeSource: "animations/mixamorig_Neck_rotation_agree.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightArm_rotation_agree.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightFoot
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightFoot_rotation_agree.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightForeArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightForeArm_rotation_agree.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHand
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHand_rotation_agree.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex1_rotation_agree.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex2_rotation_agree.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex3_rotation_agree.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex4_rotation_agree.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle1_rotation_agree.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle2_rotation_agree.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle3_rotation_agree.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle4_rotation_agree.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky1_rotation_agree.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky2_rotation_agree.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky3_rotation_agree.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky4_rotation_agree.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing1_rotation_agree.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing2_rotation_agree.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing3_rotation_agree.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing4_rotation_agree.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb1_rotation_agree.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb2_rotation_agree.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb3_rotation_agree.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb4_rotation_agree.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightLeg_rotation_agree.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightShoulder
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightShoulder_rotation_agree.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightToe_End
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightToe_End_rotation_agree.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightToeBase
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightToeBase_rotation_agree.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightUpLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightUpLeg_rotation_agree.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine1
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine1_rotation_agree.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine2
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine2_rotation_agree.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine_rotation_agree.qad"
        }
    }
    TimelineAnimation {
        id: happy_timeline_anim
        duration: 1833 / node.tempo
        from: 0
        to: 1833
        running: false
        loops: 1
        onFinished: if (node.currentAction === "happy" || node.currentAction === "agree") node.currentAction = "idle"
    }
    TimelineAnimationNode { id: clip_happy_timeline; timeline: happy_timeline; animation: happy_timeline_anim }
    Timeline {
        id: shy_timeline
        objectName: "shy"
        property real framesPerSecond: 1000
        startFrame: 0
        endFrame: 2567
        currentFrame: 0
        enabled: false  // sampled by the blend tree below instead
        KeyframeGroup {
            target: mixamorig_Head
            property: "rotation"
            keyframeSource: "animations/mixamorig_Head_rotation_headShake.qad"
        }
        KeyframeGroup {
            target: mixamorig_HeadTop_End
            property: "rotation"
            keyframeSource: "animations/mixamorig_HeadTop_End_rotation_headShake.qad"
        }
        KeyframeGroup {
            target: mixamorig_Hips
            property: "position"
            keyframeSource: "animations/mixamorig_Hips_position_headShake.qad"
        }
        KeyframeGroup {
            target: mixamorig_Hips
            property: "rotation"
            keyframeSource: "animations/mixamorig_Hips_rotation_headShake.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftArm_rotation_headShake.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftFoot
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftFoot_rotation_headShake.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftForeArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftForeArm_rotation_headShake.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHand
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHand_rotation_headShake.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex1_rotation_headShake.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex2_rotation_headShake.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex3_rotation_headShake.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex4_rotation_headShake.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle1_rotation_headShake.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle2_rotation_headShake.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle3_rotation_headShake.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle4_rotation_headShake.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky1_rotation_headShake.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky2_rotation_headShake.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky3_rotation_headShake.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky4_rotation_headShake.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing1_rotation_headShake.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing2_rotation_headShake.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing3_rotation_headShake.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing4_rotation_headShake.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb1_rotation_headShake.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb2_rotation_headShake.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb3_rotation_headShake.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb4_rotation_headShake.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftLeg_rotation_headShake.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftShoulder
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftShoulder_rotation_headShake.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftToe_End
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftToe_End_rotation_headShake.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftToeBase
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftToeBase_rotation_headShake.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftUpLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftUpLeg_rotation_headShake.qad"
        }
        KeyframeGroup {
            target: mixamorig_Neck
            property: "rotation"
            keyframeSource: "animations/mixamorig_Neck_rotation_headShake.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightArm_rotation_headShake.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightFoot
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightFoot_rotation_headShake.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightForeArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightForeArm_rotation_headShake.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHand
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHand_rotation_headShake.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex1_rotation_headShake.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex2_rotation_headShake.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex3_rotation_headShake.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex4_rotation_headShake.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle1_rotation_headShake.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle2_rotation_headShake.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle3_rotation_headShake.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle4_rotation_headShake.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky1_rotation_headShake.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky2_rotation_headShake.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky3_rotation_headShake.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky4_rotation_headShake.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing1_rotation_headShake.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing2_rotation_headShake.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing3_rotation_headShake.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing4_rotation_headShake.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb1_rotation_headShake.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb2_rotation_headShake.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb3_rotation_headShake.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb4_rotation_headShake.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightLeg_rotation_headShake.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightShoulder
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightShoulder_rotation_headShake.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightToe_End
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightToe_End_rotation_headShake.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightToeBase
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightToeBase_rotation_headShake.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightUpLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightUpLeg_rotation_headShake.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine1
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine1_rotation_headShake.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine2
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine2_rotation_headShake.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine_rotation_headShake.qad"
        }
    }
    TimelineAnimation {
        id: shy_timeline_anim
        duration: 2567 / node.tempo
        from: 0
        to: 2567
        running: false
        loops: 1
        onFinished: if (node.currentAction === "shy" || node.currentAction === "headShake") node.currentAction = "idle"
    }
    TimelineAnimationNode { id: clip_shy_timeline; timeline: shy_timeline; animation: shy_timeline_anim }
    Timeline {
        id: surprise_timeline
        objectName: "surprise"
        property real framesPerSecond: 1000
        startFrame: 0
        endFrame: 67
        currentFrame: 0
        enabled: false  // sampled by the blend tree below instead
        KeyframeGroup {
            target: mixamorig_Head
            property: "rotation"
            keyframeSource: "animations/mixamorig_Head_rotation_sneak.qad"
        }
        KeyframeGroup {
            target: mixamorig_HeadTop_End
            property: "rotation"
            keyframeSource: "animations/mixamorig_HeadTop_End_rotation_sneak.qad"
        }
        KeyframeGroup {
            target: mixamorig_Hips
            property: "position"
            keyframeSource: "animations/mixamorig_Hips_position_sneak.qad"
        }
        KeyframeGroup {
            target: mixamorig_Hips
            property: "rotation"
            keyframeSource: "animations/mixamorig_Hips_rotation_sneak.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftArm_rotation_sneak.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftFoot
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftFoot_rotation_sneak.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftForeArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftForeArm_rotation_sneak.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHand
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHand_rotation_sneak.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex1_rotation_sneak.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex2_rotation_sneak.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex3_rotation_sneak.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex4_rotation_sneak.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle1_rotation_sneak.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle2_rotation_sneak.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle3_rotation_sneak.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle4_rotation_sneak.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky1_rotation_sneak.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky2_rotation_sneak.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky3_rotation_sneak.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky4_rotation_sneak.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing1_rotation_sneak.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing2_rotation_sneak.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing3_rotation_sneak.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing4_rotation_sneak.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb1_rotation_sneak.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb2_rotation_sneak.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb3_rotation_sneak.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb4_rotation_sneak.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftLeg_rotation_sneak.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftShoulder
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftShoulder_rotation_sneak.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftToe_End
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftToe_End_rotation_sneak.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftToeBase
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftToeBase_rotation_sneak.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftUpLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftUpLeg_rotation_sneak.qad"
        }
        KeyframeGroup {
            target: mixamorig_Neck
            property: "rotation"
            keyframeSource: "animations/mixamorig_Neck_rotation_sneak.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightArm_rotation_sneak.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightFoot
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightFoot_rotation_sneak.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightForeArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightForeArm_rotation_sneak.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHand
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHand_rotation_sneak.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex1_rotation_sneak.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex2_rotation_sneak.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex3_rotation_sneak.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex4_rotation_sneak.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle1_rotation_sneak.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle2_rotation_sneak.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle3_rotation_sneak.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle4_rotation_sneak.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky1_rotation_sneak.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky2_rotation_sneak.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky3_rotation_sneak.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky4_rotation_sneak.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing1_rotation_sneak.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing2_rotation_sneak.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing3_rotation_sneak.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing4_rotation_sneak.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb1_rotation_sneak.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb2_rotation_sneak.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb3_rotation_sneak.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb4_rotation_sneak.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightLeg_rotation_sneak.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightShoulder
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightShoulder_rotation_sneak.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightToe_End
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightToe_End_rotation_sneak.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightToeBase
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightToeBase_rotation_sneak.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightUpLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightUpLeg_rotation_sneak.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine1
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine1_rotation_sneak.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine2
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine2_rotation_sneak.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine_rotation_sneak.qad"
        }
    }
    TimelineAnimation {
        id: surprise_timeline_anim
        duration: 1500 / node.tempo
        from: 0
        to: 67
        running: false
        loops: 1
        easing.type: Easing.OutCubic
        onFinished: if (node.currentAction === "surprise" || node.currentAction === "sneak_pose") node.currentAction = "idle"
    }
    TimelineAnimationNode { id: clip_surprise_timeline; timeline: surprise_timeline; animation: surprise_timeline_anim }
    Timeline {
        id: dance_timeline
        objectName: "dance"
        property real framesPerSecond: 1000
        startFrame: 0
        endFrame: 18233
        currentFrame: 0
        enabled: false  // sampled by the blend tree below instead
        KeyframeGroup {
            target: mixamorig_Head
            property: "position"
            keyframeSource: "animations/mixamorig_Head_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_Head
            property: "rotation"
            keyframeSource: "animations/mixamorig_Head_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_HeadTop_End
            property: "position"
            keyframeSource: "animations/mixamorig_HeadTop_End_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_HeadTop_End
            property: "rotation"
            keyframeSource: "animations/mixamorig_HeadTop_End_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_Hips
            property: "position"
            keyframeSource: "animations/mixamorig_Hips_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_Hips
            property: "rotation"
            keyframeSource: "animations/mixamorig_Hips_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftArm
            property: "position"
            keyframeSource: "animations/mixamorig_LeftArm_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftArm_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftFoot
            property: "position"
            keyframeSource: "animations/mixamorig_LeftFoot_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftFoot
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftFoot_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftForeArm
            property: "position"
            keyframeSource: "animations/mixamorig_LeftForeArm_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftForeArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftForeArm_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHand
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHand_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHand
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHand_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex1
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandIndex1_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex1_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex2
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandIndex2_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex2_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex3
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandIndex3_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex3_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex4
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandIndex4_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex4_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle1
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandMiddle1_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle1_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle2
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandMiddle2_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle2_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle3
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandMiddle3_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle3_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle4
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandMiddle4_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle4_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky1
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandPinky1_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky1_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky2
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandPinky2_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky2_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky3
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandPinky3_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky3_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky4
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandPinky4_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky4_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing1
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandRing1_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing1_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing2
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandRing2_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing2_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing3
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandRing3_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing3_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing4
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandRing4_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing4_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb1
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandThumb1_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb1_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb2
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandThumb2_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb2_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb3
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandThumb3_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb3_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb4
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandThumb4_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb4_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftLeg
            property: "position"
            keyframeSource: "animations/mixamorig_LeftLeg_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftLeg_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftShoulder
            property: "position"
            keyframeSource: "animations/mixamorig_LeftShoulder_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftShoulder
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftShoulder_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftToe_End
            property: "position"
            keyframeSource: "animations/mixamorig_LeftToe_End_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftToe_End
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftToe_End_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftToeBase
            property: "position"
            keyframeSource: "animations/mixamorig_LeftToeBase_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftToeBase
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftToeBase_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftUpLeg
            property: "position"
            keyframeSource: "animations/mixamorig_LeftUpLeg_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftUpLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftUpLeg_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_Neck
            property: "position"
            keyframeSource: "animations/mixamorig_Neck_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_Neck
            property: "rotation"
            keyframeSource: "animations/mixamorig_Neck_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightArm
            property: "position"
            keyframeSource: "animations/mixamorig_RightArm_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightArm_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightFoot
            property: "position"
            keyframeSource: "animations/mixamorig_RightFoot_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightFoot
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightFoot_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightForeArm
            property: "position"
            keyframeSource: "animations/mixamorig_RightForeArm_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightForeArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightForeArm_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHand
            property: "position"
            keyframeSource: "animations/mixamorig_RightHand_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHand
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHand_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex1
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandIndex1_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex1_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex2
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandIndex2_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex2_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex3
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandIndex3_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex3_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex4
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandIndex4_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex4_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle1
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandMiddle1_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle1_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle2
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandMiddle2_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle2_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle3
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandMiddle3_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle3_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle4
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandMiddle4_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle4_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky1
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandPinky1_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky1_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky2
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandPinky2_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky2_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky3
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandPinky3_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky3_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky4
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandPinky4_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky4_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing1
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandRing1_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing1_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing2
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandRing2_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing2_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing3
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandRing3_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing3_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing4
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandRing4_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing4_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb1
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandThumb1_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb1_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb2
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandThumb2_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb2_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb3
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandThumb3_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb3_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb4
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandThumb4_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb4_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightLeg
            property: "position"
            keyframeSource: "animations/mixamorig_RightLeg_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightLeg_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightShoulder
            property: "position"
            keyframeSource: "animations/mixamorig_RightShoulder_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightShoulder
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightShoulder_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightToe_End
            property: "position"
            keyframeSource: "animations/mixamorig_RightToe_End_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightToe_End
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightToe_End_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightToeBase
            property: "position"
            keyframeSource: "animations/mixamorig_RightToeBase_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightToeBase
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightToeBase_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightUpLeg
            property: "position"
            keyframeSource: "animations/mixamorig_RightUpLeg_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightUpLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightUpLeg_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine1
            property: "position"
            keyframeSource: "animations/mixamorig_Spine1_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine1
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine1_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine2
            property: "position"
            keyframeSource: "animations/mixamorig_Spine2_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine2
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine2_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine
            property: "position"
            keyframeSource: "animations/mixamorig_Spine_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine_rotation_dance.qad"
        }
    }
    TimelineAnimation {
        id: dance_timeline_anim
        duration: 18233 / node.tempo
        from: 0
        to: 18233
        running: false
        loops: Animation.Infinite
    }
    TimelineAnimationNode { id: clip_dance_timeline; timeline: dance_timeline; animation: dance_timeline_anim }
    Timeline {
        id: wave_timeline
        objectName: "wave"
        property real framesPerSecond: 1000
        startFrame: 0
        endFrame: 18233
        currentFrame: 0
        enabled: false  // sampled by the blend tree below instead
        KeyframeGroup {
            target: mixamorig_Head
            property: "position"
            keyframeSource: "animations/mixamorig_Head_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_Head
            property: "rotation"
            keyframeSource: "animations/mixamorig_Head_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_HeadTop_End
            property: "position"
            keyframeSource: "animations/mixamorig_HeadTop_End_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_HeadTop_End
            property: "rotation"
            keyframeSource: "animations/mixamorig_HeadTop_End_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_Hips
            property: "position"
            keyframeSource: "animations/mixamorig_Hips_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_Hips
            property: "rotation"
            keyframeSource: "animations/mixamorig_Hips_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftArm
            property: "position"
            keyframeSource: "animations/mixamorig_LeftArm_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftArm_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftFoot
            property: "position"
            keyframeSource: "animations/mixamorig_LeftFoot_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftFoot
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftFoot_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftForeArm
            property: "position"
            keyframeSource: "animations/mixamorig_LeftForeArm_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftForeArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftForeArm_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHand
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHand_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHand
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHand_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex1
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandIndex1_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex1_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex2
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandIndex2_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex2_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex3
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandIndex3_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex3_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex4
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandIndex4_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex4_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle1
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandMiddle1_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle1_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle2
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandMiddle2_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle2_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle3
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandMiddle3_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle3_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle4
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandMiddle4_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle4_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky1
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandPinky1_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky1_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky2
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandPinky2_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky2_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky3
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandPinky3_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky3_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky4
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandPinky4_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky4_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing1
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandRing1_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing1_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing2
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandRing2_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing2_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing3
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandRing3_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing3_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing4
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandRing4_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing4_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb1
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandThumb1_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb1_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb2
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandThumb2_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb2_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb3
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandThumb3_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb3_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb4
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandThumb4_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb4_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftLeg
            property: "position"
            keyframeSource: "animations/mixamorig_LeftLeg_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftLeg_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftShoulder
            property: "position"
            keyframeSource: "animations/mixamorig_LeftShoulder_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftShoulder
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftShoulder_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftToe_End
            property: "position"
            keyframeSource: "animations/mixamorig_LeftToe_End_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftToe_End
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftToe_End_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftToeBase
            property: "position"
            keyframeSource: "animations/mixamorig_LeftToeBase_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftToeBase
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftToeBase_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftUpLeg
            property: "position"
            keyframeSource: "animations/mixamorig_LeftUpLeg_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftUpLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftUpLeg_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_Neck
            property: "position"
            keyframeSource: "animations/mixamorig_Neck_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_Neck
            property: "rotation"
            keyframeSource: "animations/mixamorig_Neck_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightArm
            property: "position"
            keyframeSource: "animations/mixamorig_RightArm_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightArm_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightFoot
            property: "position"
            keyframeSource: "animations/mixamorig_RightFoot_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightFoot
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightFoot_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightForeArm
            property: "position"
            keyframeSource: "animations/mixamorig_RightForeArm_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightForeArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightForeArm_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHand
            property: "position"
            keyframeSource: "animations/mixamorig_RightHand_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHand
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHand_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex1
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandIndex1_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex1_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex2
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandIndex2_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex2_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex3
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandIndex3_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex3_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex4
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandIndex4_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex4_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle1
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandMiddle1_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle1_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle2
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandMiddle2_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle2_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle3
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandMiddle3_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle3_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle4
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandMiddle4_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle4_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky1
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandPinky1_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky1_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky2
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandPinky2_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky2_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky3
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandPinky3_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky3_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky4
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandPinky4_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky4_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing1
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandRing1_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing1_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing2
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandRing2_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing2_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing3
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandRing3_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing3_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing4
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandRing4_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing4_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb1
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandThumb1_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb1_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb2
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandThumb2_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb2_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb3
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandThumb3_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb3_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb4
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandThumb4_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb4_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightLeg
            property: "position"
            keyframeSource: "animations/mixamorig_RightLeg_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightLeg_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightShoulder
            property: "position"
            keyframeSource: "animations/mixamorig_RightShoulder_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightShoulder
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightShoulder_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightToe_End
            property: "position"
            keyframeSource: "animations/mixamorig_RightToe_End_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightToe_End
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightToe_End_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightToeBase
            property: "position"
            keyframeSource: "animations/mixamorig_RightToeBase_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightToeBase
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightToeBase_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightUpLeg
            property: "position"
            keyframeSource: "animations/mixamorig_RightUpLeg_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightUpLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightUpLeg_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine1
            property: "position"
            keyframeSource: "animations/mixamorig_Spine1_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine1
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine1_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine2
            property: "position"
            keyframeSource: "animations/mixamorig_Spine2_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine2
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine2_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine
            property: "position"
            keyframeSource: "animations/mixamorig_Spine_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine_rotation_dance.qad"
        }
    }
    TimelineAnimation {
        id: wave_timeline_anim
        duration: 2000 / node.tempo
        from: 0
        to: 2000
        running: false
        loops: 1
        onFinished: if (node.currentAction === "wave") node.currentAction = "idle"
    }
    TimelineAnimationNode { id: clip_wave_timeline; timeline: wave_timeline; animation: wave_timeline_anim }
    Timeline {
        id: cheer_timeline
        objectName: "cheer"
        property real framesPerSecond: 1000
        startFrame: 0
        endFrame: 18233
        currentFrame: 0
        enabled: false  // sampled by the blend tree below instead
        KeyframeGroup {
            target: mixamorig_Head
            property: "position"
            keyframeSource: "animations/mixamorig_Head_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_Head
            property: "rotation"
            keyframeSource: "animations/mixamorig_Head_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_HeadTop_End
            property: "position"
            keyframeSource: "animations/mixamorig_HeadTop_End_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_HeadTop_End
            property: "rotation"
            keyframeSource: "animations/mixamorig_HeadTop_End_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_Hips
            property: "position"
            keyframeSource: "animations/mixamorig_Hips_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_Hips
            property: "rotation"
            keyframeSource: "animations/mixamorig_Hips_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftArm
            property: "position"
            keyframeSource: "animations/mixamorig_LeftArm_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftArm_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftFoot
            property: "position"
            keyframeSource: "animations/mixamorig_LeftFoot_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftFoot
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftFoot_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftForeArm
            property: "position"
            keyframeSource: "animations/mixamorig_LeftForeArm_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftForeArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftForeArm_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHand
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHand_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHand
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHand_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex1
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandIndex1_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex1_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex2
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandIndex2_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex2_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex3
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandIndex3_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex3_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex4
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandIndex4_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex4_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle1
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandMiddle1_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle1_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle2
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandMiddle2_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle2_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle3
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandMiddle3_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle3_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle4
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandMiddle4_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle4_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky1
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandPinky1_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky1_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky2
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandPinky2_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky2_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky3
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandPinky3_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky3_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky4
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandPinky4_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky4_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing1
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandRing1_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing1_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing2
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandRing2_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing2_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing3
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandRing3_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing3_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing4
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandRing4_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing4_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb1
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandThumb1_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb1_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb2
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandThumb2_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb2_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb3
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandThumb3_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb3_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb4
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandThumb4_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb4_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftLeg
            property: "position"
            keyframeSource: "animations/mixamorig_LeftLeg_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftLeg_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftShoulder
            property: "position"
            keyframeSource: "animations/mixamorig_LeftShoulder_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftShoulder
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftShoulder_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftToe_End
            property: "position"
            keyframeSource: "animations/mixamorig_LeftToe_End_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftToe_End
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftToe_End_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftToeBase
            property: "position"
            keyframeSource: "animations/mixamorig_LeftToeBase_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftToeBase
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftToeBase_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftUpLeg
            property: "position"
            keyframeSource: "animations/mixamorig_LeftUpLeg_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftUpLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftUpLeg_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_Neck
            property: "position"
            keyframeSource: "animations/mixamorig_Neck_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_Neck
            property: "rotation"
            keyframeSource: "animations/mixamorig_Neck_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightArm
            property: "position"
            keyframeSource: "animations/mixamorig_RightArm_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightArm_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightFoot
            property: "position"
            keyframeSource: "animations/mixamorig_RightFoot_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightFoot
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightFoot_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightForeArm
            property: "position"
            keyframeSource: "animations/mixamorig_RightForeArm_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightForeArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightForeArm_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHand
            property: "position"
            keyframeSource: "animations/mixamorig_RightHand_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHand
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHand_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex1
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandIndex1_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex1_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex2
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandIndex2_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex2_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex3
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandIndex3_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex3_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex4
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandIndex4_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex4_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle1
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandMiddle1_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle1_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle2
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandMiddle2_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle2_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle3
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandMiddle3_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle3_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle4
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandMiddle4_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle4_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky1
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandPinky1_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky1_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky2
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandPinky2_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky2_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky3
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandPinky3_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky3_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky4
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandPinky4_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky4_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing1
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandRing1_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing1_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing2
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandRing2_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing2_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing3
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandRing3_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing3_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing4
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandRing4_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing4_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb1
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandThumb1_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb1_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb2
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandThumb2_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb2_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb3
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandThumb3_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb3_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb4
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandThumb4_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb4_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightLeg
            property: "position"
            keyframeSource: "animations/mixamorig_RightLeg_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightLeg_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightShoulder
            property: "position"
            keyframeSource: "animations/mixamorig_RightShoulder_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightShoulder
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightShoulder_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightToe_End
            property: "position"
            keyframeSource: "animations/mixamorig_RightToe_End_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightToe_End
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightToe_End_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightToeBase
            property: "position"
            keyframeSource: "animations/mixamorig_RightToeBase_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightToeBase
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightToeBase_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightUpLeg
            property: "position"
            keyframeSource: "animations/mixamorig_RightUpLeg_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightUpLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightUpLeg_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine1
            property: "position"
            keyframeSource: "animations/mixamorig_Spine1_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine1
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine1_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine2
            property: "position"
            keyframeSource: "animations/mixamorig_Spine2_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine2
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine2_rotation_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine
            property: "position"
            keyframeSource: "animations/mixamorig_Spine_position_dance.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine_rotation_dance.qad"
        }
    }
    TimelineAnimation {
        id: cheer_timeline_anim
        duration: 3000 / node.tempo
        from: 11000
        to: 14000
        running: false
        loops: 1
        onFinished: if (node.currentAction === "cheer" || node.currentAction === "Jump") node.currentAction = "idle"
    }
    TimelineAnimationNode { id: clip_cheer_timeline; timeline: cheer_timeline; animation: cheer_timeline_anim }
    Timeline {
        id: sim_land_soft_timeline
        objectName: "sim_land_soft"
        property real framesPerSecond: 1000
        startFrame: 0
        endFrame: 2480
        currentFrame: 0
        enabled: false  // sampled by the blend tree below instead
        KeyframeGroup {
            target: mixamorig_Head
            property: "rotation"
            keyframeSource: "animations/mixamorig_Head_rotation_simLandSoft.qad"
        }
        KeyframeGroup {
            target: mixamorig_HeadTop_End
            property: "rotation"
            keyframeSource: "animations/mixamorig_HeadTop_End_rotation_simLandSoft.qad"
        }
        KeyframeGroup {
            target: mixamorig_Hips
            property: "position"
            keyframeSource: "animations/mixamorig_Hips_position_simLandSoft.qad"
        }
        KeyframeGroup {
            target: mixamorig_Hips
            property: "rotation"
            keyframeSource: "animations/mixamorig_Hips_rotation_simLandSoft.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftArm_rotation_simLandSoft.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftFoot
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftFoot_rotation_simLandSoft.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftForeArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftForeArm_rotation_simLandSoft.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHand
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHand_rotation_simLandSoft.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex1_rotation_simLandSoft.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex2_rotation_simLandSoft.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex3_rotation_simLandSoft.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex4_rotation_simLandSoft.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle1_rotation_simLandSoft.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle2_rotation_simLandSoft.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle3_rotation_simLandSoft.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle4_rotation_simLandSoft.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky1_rotation_simLandSoft.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky2_rotation_simLandSoft.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky3_rotation_simLandSoft.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky4_rotation_simLandSoft.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing1_rotation_simLandSoft.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing2_rotation_simLandSoft.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing3_rotation_simLandSoft.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing4_rotation_simLandSoft.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb1_rotation_simLandSoft.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb2_rotation_simLandSoft.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb3_rotation_simLandSoft.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb4_rotation_simLandSoft.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftLeg_rotation_simLandSoft.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftShoulder
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftShoulder_rotation_simLandSoft.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftToe_End
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftToe_End_rotation_simLandSoft.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftToeBase
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftToeBase_rotation_simLandSoft.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftUpLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftUpLeg_rotation_simLandSoft.qad"
        }
        KeyframeGroup {
            target: mixamorig_Neck
            property: "rotation"
            keyframeSource: "animations/mixamorig_Neck_rotation_simLandSoft.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightArm_rotation_simLandSoft.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightFoot
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightFoot_rotation_simLandSoft.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightForeArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightForeArm_rotation_simLandSoft.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHand
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHand_rotation_simLandSoft.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex1_rotation_simLandSoft.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex2_rotation_simLandSoft.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex3_rotation_simLandSoft.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex4_rotation_simLandSoft.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle1_rotation_simLandSoft.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle2_rotation_simLandSoft.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle3_rotation_simLandSoft.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle4_rotation_simLandSoft.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky1_rotation_simLandSoft.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky2_rotation_simLandSoft.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky3_rotation_simLandSoft.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky4_rotation_simLandSoft.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing1_rotation_simLandSoft.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing2_rotation_simLandSoft.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing3_rotation_simLandSoft.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing4_rotation_simLandSoft.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb1_rotation_simLandSoft.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb2_rotation_simLandSoft.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb3_rotation_simLandSoft.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb4_rotation_simLandSoft.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightLeg_rotation_simLandSoft.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightShoulder
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightShoulder_rotation_simLandSoft.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightToe_End
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightToe_End_rotation_simLandSoft.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightToeBase
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightToeBase_rotation_simLandSoft.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightUpLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightUpLeg_rotation_simLandSoft.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine1
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine1_rotation_simLandSoft.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine2
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine2_rotation_simLandSoft.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine_rotation_simLandSoft.qad"
        }
    }
    TimelineAnimation {
        id: sim_land_soft_timeline_anim
        duration: 2480 / node.tempo
        from: 0
        to: 2480
        running: false
        loops: 1
        onFinished: if (node.currentAction === "sim_land_soft") node.currentAction = "idle"
    }
    TimelineAnimationNode { id: clip_sim_land_soft_timeline; timeline: sim_land_soft_timeline; animation: sim_land_soft_timeline_anim }
    Timeline {
        id: sim_land_hard_timeline
        objectName: "sim_land_hard"
        property real framesPerSecond: 1000
        startFrame: 0
        endFrame: 2480
        currentFrame: 0
        enabled: false  // sampled by the blend tree below instead
        KeyframeGroup {
            target: mixamorig_Head
            property: "rotation"
            keyframeSource: "animations/mixamorig_Head_rotation_simLandHard.qad"
        }
        KeyframeGroup {
            target: mixamorig_HeadTop_End
            property: "rotation"
            keyframeSource: "animations/mixamorig_HeadTop_End_rotation_simLandHard.qad"
        }
        KeyframeGroup {
            target: mixamorig_Hips
            property: "position"
            keyframeSource: "animations/mixamorig_Hips_position_simLandHard.qad"
        }
        KeyframeGroup {
            target: mixamorig_Hips
            property: "rotation"
            keyframeSource: "animations/mixamorig_Hips_rotation_simLandHard.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftArm_rotation_simLandHard.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftFoot
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftFoot_rotation_simLandHard.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftForeArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftForeArm_rotation_simLandHard.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHand
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHand_rotation_simLandHard.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex1_rotation_simLandHard.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex2_rotation_simLandHard.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex3_rotation_simLandHard.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex4_rotation_simLandHard.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle1_rotation_simLandHard.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle2_rotation_simLandHard.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle3_rotation_simLandHard.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle4_rotation_simLandHard.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky1_rotation_simLandHard.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky2_rotation_simLandHard.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky3_rotation_simLandHard.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky4_rotation_simLandHard.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing1_rotation_simLandHard.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing2_rotation_simLandHard.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing3_rotation_simLandHard.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing4_rotation_simLandHard.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb1_rotation_simLandHard.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb2_rotation_simLandHard.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb3_rotation_simLandHard.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb4_rotation_simLandHard.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftLeg_rotation_simLandHard.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftShoulder
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftShoulder_rotation_simLandHard.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftToe_End
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftToe_End_rotation_simLandHard.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftToeBase
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftToeBase_rotation_simLandHard.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftUpLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftUpLeg_rotation_simLandHard.qad"
        }
        KeyframeGroup {
            target: mixamorig_Neck
            property: "rotation"
            keyframeSource: "animations/mixamorig_Neck_rotation_simLandHard.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightArm_rotation_simLandHard.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightFoot
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightFoot_rotation_simLandHard.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightForeArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightForeArm_rotation_simLandHard.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHand
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHand_rotation_simLandHard.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex1_rotation_simLandHard.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex2_rotation_simLandHard.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex3_rotation_simLandHard.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex4_rotation_simLandHard.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle1_rotation_simLandHard.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle2_rotation_simLandHard.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle3_rotation_simLandHard.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle4_rotation_simLandHard.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky1_rotation_simLandHard.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky2_rotation_simLandHard.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky3_rotation_simLandHard.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky4_rotation_simLandHard.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing1_rotation_simLandHard.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing2_rotation_simLandHard.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing3_rotation_simLandHard.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing4_rotation_simLandHard.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb1_rotation_simLandHard.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb2_rotation_simLandHard.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb3_rotation_simLandHard.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb4_rotation_simLandHard.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightLeg_rotation_simLandHard.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightShoulder
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightShoulder_rotation_simLandHard.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightToe_End
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightToe_End_rotation_simLandHard.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightToeBase
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightToeBase_rotation_simLandHard.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightUpLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightUpLeg_rotation_simLandHard.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine1
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine1_rotation_simLandHard.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine2
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine2_rotation_simLandHard.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine_rotation_simLandHard.qad"
        }
    }
    TimelineAnimation {
        id: sim_land_hard_timeline_anim
        duration: 2480 / node.tempo
        from: 0
        to: 2480
        running: false
        loops: 1
        onFinished: if (node.currentAction === "sim_land_hard") node.currentAction = "idle"
    }
    TimelineAnimationNode { id: clip_sim_land_hard_timeline; timeline: sim_land_hard_timeline; animation: sim_land_hard_timeline_anim }
    Timeline {
        id: sim_stumble_back_timeline
        objectName: "sim_stumble_back"
        property real framesPerSecond: 1000
        startFrame: 0
        endFrame: 2480
        currentFrame: 0
        enabled: false  // sampled by the blend tree below instead
        KeyframeGroup {
            target: mixamorig_Head
            property: "rotation"
            keyframeSource: "animations/mixamorig_Head_rotation_simStumbleBack.qad"
        }
        KeyframeGroup {
            target: mixamorig_HeadTop_End
            property: "rotation"
            keyframeSource: "animations/mixamorig_HeadTop_End_rotation_simStumbleBack.qad"
        }
        KeyframeGroup {
            target: mixamorig_Hips
            property: "position"
            keyframeSource: "animations/mixamorig_Hips_position_simStumbleBack.qad"
        }
        KeyframeGroup {
            target: mixamorig_Hips
            property: "rotation"
            keyframeSource: "animations/mixamorig_Hips_rotation_simStumbleBack.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftArm_rotation_simStumbleBack.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftFoot
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftFoot_rotation_simStumbleBack.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftForeArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftForeArm_rotation_simStumbleBack.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHand
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHand_rotation_simStumbleBack.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex1_rotation_simStumbleBack.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex2_rotation_simStumbleBack.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex3_rotation_simStumbleBack.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex4_rotation_simStumbleBack.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle1_rotation_simStumbleBack.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle2_rotation_simStumbleBack.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle3_rotation_simStumbleBack.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle4_rotation_simStumbleBack.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky1_rotation_simStumbleBack.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky2_rotation_simStumbleBack.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky3_rotation_simStumbleBack.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky4_rotation_simStumbleBack.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing1_rotation_simStumbleBack.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing2_rotation_simStumbleBack.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing3_rotation_simStumbleBack.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing4_rotation_simStumbleBack.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb1_rotation_simStumbleBack.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb2_rotation_simStumbleBack.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb3_rotation_simStumbleBack.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb4_rotation_simStumbleBack.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftLeg_rotation_simStumbleBack.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftShoulder
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftShoulder_rotation_simStumbleBack.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftToe_End
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftToe_End_rotation_simStumbleBack.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftToeBase
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftToeBase_rotation_simStumbleBack.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftUpLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftUpLeg_rotation_simStumbleBack.qad"
        }
        KeyframeGroup {
            target: mixamorig_Neck
            property: "rotation"
            keyframeSource: "animations/mixamorig_Neck_rotation_simStumbleBack.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightArm_rotation_simStumbleBack.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightFoot
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightFoot_rotation_simStumbleBack.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightForeArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightForeArm_rotation_simStumbleBack.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHand
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHand_rotation_simStumbleBack.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex1_rotation_simStumbleBack.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex2_rotation_simStumbleBack.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex3_rotation_simStumbleBack.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex4_rotation_simStumbleBack.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle1_rotation_simStumbleBack.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle2_rotation_simStumbleBack.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle3_rotation_simStumbleBack.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle4_rotation_simStumbleBack.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky1_rotation_simStumbleBack.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky2_rotation_simStumbleBack.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky3_rotation_simStumbleBack.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky4_rotation_simStumbleBack.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing1_rotation_simStumbleBack.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing2_rotation_simStumbleBack.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing3_rotation_simStumbleBack.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing4_rotation_simStumbleBack.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb1_rotation_simStumbleBack.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb2_rotation_simStumbleBack.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb3_rotation_simStumbleBack.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb4_rotation_simStumbleBack.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightLeg_rotation_simStumbleBack.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightShoulder
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightShoulder_rotation_simStumbleBack.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightToe_End
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightToe_End_rotation_simStumbleBack.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightToeBase
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightToeBase_rotation_simStumbleBack.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightUpLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightUpLeg_rotation_simStumbleBack.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine1
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine1_rotation_simStumbleBack.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine2
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine2_rotation_simStumbleBack.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine_rotation_simStumbleBack.qad"
        }
    }
    TimelineAnimation {
        id: sim_stumble_back_timeline_anim
        duration: 2480 / node.tempo
        from: 0
        to: 2480
        running: false
        loops: 1
        onFinished: if (node.currentAction === "sim_stumble_back") node.currentAction = "idle"
    }
    TimelineAnimationNode { id: clip_sim_stumble_back_timeline; timeline: sim_stumble_back_timeline; animation: sim_stumble_back_timeline_anim }
    Timeline {
        id: sim_stumble_side_timeline
        objectName: "sim_stumble_side"
        property real framesPerSecond: 1000
        startFrame: 0
        endFrame: 2480
        currentFrame: 0
        enabled: false  // sampled by the blend tree below instead
        KeyframeGroup {
            target: mixamorig_Head
            property: "rotation"
            keyframeSource: "animations/mixamorig_Head_rotation_simStumbleSide.qad"
        }
        KeyframeGroup {
            target: mixamorig_HeadTop_End
            property: "rotation"
            keyframeSource: "animations/mixamorig_HeadTop_End_rotation_simStumbleSide.qad"
        }
        KeyframeGroup {
            target: mixamorig_Hips
            property: "position"
            keyframeSource: "animations/mixamorig_Hips_position_simStumbleSide.qad"
        }
        KeyframeGroup {
            target: mixamorig_Hips
            property: "rotation"
            keyframeSource: "animations/mixamorig_Hips_rotation_simStumbleSide.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftArm_rotation_simStumbleSide.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftFoot
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftFoot_rotation_simStumbleSide.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftForeArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftForeArm_rotation_simStumbleSide.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHand
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHand_rotation_simStumbleSide.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex1_rotation_simStumbleSide.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex2_rotation_simStumbleSide.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex3_rotation_simStumbleSide.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex4_rotation_simStumbleSide.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle1_rotation_simStumbleSide.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle2_rotation_simStumbleSide.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle3_rotation_simStumbleSide.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle4_rotation_simStumbleSide.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky1_rotation_simStumbleSide.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky2_rotation_simStumbleSide.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky3_rotation_simStumbleSide.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky4_rotation_simStumbleSide.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing1_rotation_simStumbleSide.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing2_rotation_simStumbleSide.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing3_rotation_simStumbleSide.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing4_rotation_simStumbleSide.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb1_rotation_simStumbleSide.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb2_rotation_simStumbleSide.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb3_rotation_simStumbleSide.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb4_rotation_simStumbleSide.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftLeg_rotation_simStumbleSide.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftShoulder
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftShoulder_rotation_simStumbleSide.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftToe_End
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftToe_End_rotation_simStumbleSide.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftToeBase
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftToeBase_rotation_simStumbleSide.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftUpLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftUpLeg_rotation_simStumbleSide.qad"
        }
        KeyframeGroup {
            target: mixamorig_Neck
            property: "rotation"
            keyframeSource: "animations/mixamorig_Neck_rotation_simStumbleSide.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightArm_rotation_simStumbleSide.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightFoot
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightFoot_rotation_simStumbleSide.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightForeArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightForeArm_rotation_simStumbleSide.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHand
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHand_rotation_simStumbleSide.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex1_rotation_simStumbleSide.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex2_rotation_simStumbleSide.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex3_rotation_simStumbleSide.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex4_rotation_simStumbleSide.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle1_rotation_simStumbleSide.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle2_rotation_simStumbleSide.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle3_rotation_simStumbleSide.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle4_rotation_simStumbleSide.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky1_rotation_simStumbleSide.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky2_rotation_simStumbleSide.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky3_rotation_simStumbleSide.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky4_rotation_simStumbleSide.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing1_rotation_simStumbleSide.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing2_rotation_simStumbleSide.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing3_rotation_simStumbleSide.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing4_rotation_simStumbleSide.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb1_rotation_simStumbleSide.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb2_rotation_simStumbleSide.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb3_rotation_simStumbleSide.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb4_rotation_simStumbleSide.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightLeg_rotation_simStumbleSide.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightShoulder
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightShoulder_rotation_simStumbleSide.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightToe_End
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightToe_End_rotation_simStumbleSide.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightToeBase
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightToeBase_rotation_simStumbleSide.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightUpLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightUpLeg_rotation_simStumbleSide.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine1
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine1_rotation_simStumbleSide.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine2
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine2_rotation_simStumbleSide.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine_rotation_simStumbleSide.qad"
        }
    }
    TimelineAnimation {
        id: sim_stumble_side_timeline_anim
        duration: 2480 / node.tempo
        from: 0
        to: 2480
        running: false
        loops: 1
        onFinished: if (node.currentAction === "sim_stumble_side") node.currentAction = "idle"
    }
    TimelineAnimationNode { id: clip_sim_stumble_side_timeline; timeline: sim_stumble_side_timeline; animation: sim_stumble_side_timeline_anim }
    Timeline {
        id: sim_jump_timeline
        objectName: "sim_jump"
        property real framesPerSecond: 1000
        startFrame: 0
        endFrame: 1680
        currentFrame: 0
        enabled: false  // sampled by the blend tree below instead
        KeyframeGroup {
            target: mixamorig_Head
            property: "rotation"
            keyframeSource: "animations/mixamorig_Head_rotation_simJump.qad"
        }
        KeyframeGroup {
            target: mixamorig_HeadTop_End
            property: "rotation"
            keyframeSource: "animations/mixamorig_HeadTop_End_rotation_simJump.qad"
        }
        KeyframeGroup {
            target: mixamorig_Hips
            property: "position"
            keyframeSource: "animations/mixamorig_Hips_position_simJump.qad"
        }
        KeyframeGroup {
            target: mixamorig_Hips
            property: "rotation"
            keyframeSource: "animations/mixamorig_Hips_rotation_simJump.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftArm_rotation_simJump.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftFoot
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftFoot_rotation_simJump.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftForeArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftForeArm_rotation_simJump.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHand
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHand_rotation_simJump.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex1_rotation_simJump.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex2_rotation_simJump.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex3_rotation_simJump.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex4_rotation_simJump.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle1_rotation_simJump.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle2_rotation_simJump.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle3_rotation_simJump.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle4_rotation_simJump.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky1_rotation_simJump.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky2_rotation_simJump.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky3_rotation_simJump.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky4_rotation_simJump.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing1_rotation_simJump.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing2_rotation_simJump.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing3_rotation_simJump.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing4_rotation_simJump.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb1_rotation_simJump.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb2_rotation_simJump.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb3_rotation_simJump.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb4_rotation_simJump.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftLeg_rotation_simJump.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftShoulder
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftShoulder_rotation_simJump.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftToe_End
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftToe_End_rotation_simJump.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftToeBase
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftToeBase_rotation_simJump.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftUpLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftUpLeg_rotation_simJump.qad"
        }
        KeyframeGroup {
            target: mixamorig_Neck
            property: "rotation"
            keyframeSource: "animations/mixamorig_Neck_rotation_simJump.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightArm_rotation_simJump.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightFoot
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightFoot_rotation_simJump.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightForeArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightForeArm_rotation_simJump.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHand
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHand_rotation_simJump.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex1_rotation_simJump.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex2_rotation_simJump.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex3_rotation_simJump.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex4_rotation_simJump.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle1_rotation_simJump.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle2_rotation_simJump.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle3_rotation_simJump.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle4_rotation_simJump.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky1_rotation_simJump.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky2_rotation_simJump.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky3_rotation_simJump.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky4_rotation_simJump.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing1_rotation_simJump.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing2_rotation_simJump.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing3_rotation_simJump.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing4_rotation_simJump.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb1_rotation_simJump.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb2_rotation_simJump.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb3_rotation_simJump.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb4_rotation_simJump.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightLeg_rotation_simJump.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightShoulder
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightShoulder_rotation_simJump.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightToe_End
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightToe_End_rotation_simJump.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightToeBase
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightToeBase_rotation_simJump.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightUpLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightUpLeg_rotation_simJump.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine1
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine1_rotation_simJump.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine2
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine2_rotation_simJump.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine_rotation_simJump.qad"
        }
    }
    TimelineAnimation {
        id: sim_jump_timeline_anim
        duration: 1680 / node.tempo
        from: 0
        to: 1680
        running: false
        loops: 1
        onFinished: if (node.currentAction === "sim_jump") node.currentAction = "idle"
    }
    TimelineAnimationNode { id: clip_sim_jump_timeline; timeline: sim_jump_timeline; animation: sim_jump_timeline_anim }
    Timeline {
        id: sim_balance_timeline
        objectName: "sim_balance"
        property real framesPerSecond: 1000
        startFrame: 0
        endFrame: 39960
        currentFrame: 0
        enabled: false  // sampled by the blend tree below instead
        KeyframeGroup {
            target: mixamorig_Head
            property: "rotation"
            keyframeSource: "animations/mixamorig_Head_rotation_simBalance.qad"
        }
        KeyframeGroup {
            target: mixamorig_HeadTop_End
            property: "rotation"
            keyframeSource: "animations/mixamorig_HeadTop_End_rotation_simBalance.qad"
        }
        KeyframeGroup {
            target: mixamorig_Hips
            property: "position"
            keyframeSource: "animations/mixamorig_Hips_position_simBalance.qad"
        }
        KeyframeGroup {
            target: mixamorig_Hips
            property: "rotation"
            keyframeSource: "animations/mixamorig_Hips_rotation_simBalance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftArm_rotation_simBalance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftFoot
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftFoot_rotation_simBalance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftForeArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftForeArm_rotation_simBalance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHand
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHand_rotation_simBalance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex1_rotation_simBalance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex2_rotation_simBalance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex3_rotation_simBalance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex4_rotation_simBalance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle1_rotation_simBalance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle2_rotation_simBalance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle3_rotation_simBalance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle4_rotation_simBalance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky1_rotation_simBalance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky2_rotation_simBalance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky3_rotation_simBalance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky4_rotation_simBalance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing1_rotation_simBalance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing2_rotation_simBalance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing3_rotation_simBalance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing4_rotation_simBalance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb1_rotation_simBalance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb2_rotation_simBalance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb3_rotation_simBalance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb4_rotation_simBalance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftLeg_rotation_simBalance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftShoulder
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftShoulder_rotation_simBalance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftToe_End
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftToe_End_rotation_simBalance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftToeBase
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftToeBase_rotation_simBalance.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftUpLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftUpLeg_rotation_simBalance.qad"
        }
        KeyframeGroup {
            target: mixamorig_Neck
            property: "rotation"
            keyframeSource: "animations/mixamorig_Neck_rotation_simBalance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightArm_rotation_simBalance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightFoot
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightFoot_rotation_simBalance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightForeArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightForeArm_rotation_simBalance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHand
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHand_rotation_simBalance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex1_rotation_simBalance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex2_rotation_simBalance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex3_rotation_simBalance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex4_rotation_simBalance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle1_rotation_simBalance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle2_rotation_simBalance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle3_rotation_simBalance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle4_rotation_simBalance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky1_rotation_simBalance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky2_rotation_simBalance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky3_rotation_simBalance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky4_rotation_simBalance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing1_rotation_simBalance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing2_rotation_simBalance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing3_rotation_simBalance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing4_rotation_simBalance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb1_rotation_simBalance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb2_rotation_simBalance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb3_rotation_simBalance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb4_rotation_simBalance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightLeg_rotation_simBalance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightShoulder
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightShoulder_rotation_simBalance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightToe_End
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightToe_End_rotation_simBalance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightToeBase
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightToeBase_rotation_simBalance.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightUpLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightUpLeg_rotation_simBalance.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine1
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine1_rotation_simBalance.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine2
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine2_rotation_simBalance.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine_rotation_simBalance.qad"
        }
    }
    TimelineAnimation {
        id: sim_balance_timeline_anim
        duration: 2800 / node.tempo
        from: 0
        to: 2800
        running: false
        loops: 1
        onFinished: if (node.currentAction === "sim_balance") node.currentAction = "idle"
    }
    TimelineAnimationNode { id: clip_sim_balance_timeline; timeline: sim_balance_timeline; animation: sim_balance_timeline_anim }
    Timeline {
        id: sim_dance_timeline
        objectName: "sim_dance"
        property real framesPerSecond: 1000
        startFrame: 0
        endFrame: 36520
        currentFrame: 0
        enabled: false  // sampled by the blend tree below instead
        KeyframeGroup {
            target: mixamorig_Head
            property: "rotation"
            keyframeSource: "animations/mixamorig_Head_rotation_simSamba.qad"
        }
        KeyframeGroup {
            target: mixamorig_HeadTop_End
            property: "rotation"
            keyframeSource: "animations/mixamorig_HeadTop_End_rotation_simSamba.qad"
        }
        KeyframeGroup {
            target: mixamorig_Hips
            property: "position"
            keyframeSource: "animations/mixamorig_Hips_position_simSamba.qad"
        }
        KeyframeGroup {
            target: mixamorig_Hips
            property: "rotation"
            keyframeSource: "animations/mixamorig_Hips_rotation_simSamba.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftArm_rotation_simSamba.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftFoot
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftFoot_rotation_simSamba.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftForeArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftForeArm_rotation_simSamba.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHand
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHand_rotation_simSamba.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex1_rotation_simSamba.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex2_rotation_simSamba.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex3_rotation_simSamba.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex4_rotation_simSamba.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle1_rotation_simSamba.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle2_rotation_simSamba.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle3_rotation_simSamba.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle4_rotation_simSamba.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky1_rotation_simSamba.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky2_rotation_simSamba.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky3_rotation_simSamba.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky4_rotation_simSamba.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing1_rotation_simSamba.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing2_rotation_simSamba.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing3_rotation_simSamba.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing4_rotation_simSamba.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb1_rotation_simSamba.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb2_rotation_simSamba.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb3_rotation_simSamba.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb4_rotation_simSamba.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftLeg_rotation_simSamba.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftShoulder
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftShoulder_rotation_simSamba.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftToe_End
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftToe_End_rotation_simSamba.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftToeBase
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftToeBase_rotation_simSamba.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftUpLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftUpLeg_rotation_simSamba.qad"
        }
        KeyframeGroup {
            target: mixamorig_Neck
            property: "rotation"
            keyframeSource: "animations/mixamorig_Neck_rotation_simSamba.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightArm_rotation_simSamba.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightFoot
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightFoot_rotation_simSamba.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightForeArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightForeArm_rotation_simSamba.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHand
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHand_rotation_simSamba.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex1_rotation_simSamba.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex2_rotation_simSamba.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex3_rotation_simSamba.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex4_rotation_simSamba.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle1_rotation_simSamba.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle2_rotation_simSamba.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle3_rotation_simSamba.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle4_rotation_simSamba.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky1_rotation_simSamba.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky2_rotation_simSamba.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky3_rotation_simSamba.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky4_rotation_simSamba.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing1_rotation_simSamba.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing2_rotation_simSamba.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing3_rotation_simSamba.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing4_rotation_simSamba.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb1_rotation_simSamba.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb2_rotation_simSamba.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb3_rotation_simSamba.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb4_rotation_simSamba.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightLeg_rotation_simSamba.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightShoulder
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightShoulder_rotation_simSamba.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightToe_End
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightToe_End_rotation_simSamba.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightToeBase
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightToeBase_rotation_simSamba.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightUpLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightUpLeg_rotation_simSamba.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine1
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine1_rotation_simSamba.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine2
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine2_rotation_simSamba.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine_rotation_simSamba.qad"
        }
    }
    TimelineAnimation {
        id: sim_dance_timeline_anim
        duration: 36520 / node.tempo
        from: 0
        to: 36520
        running: false
        loops: Animation.Infinite
    }
    TimelineAnimationNode { id: clip_sim_dance_timeline; timeline: sim_dance_timeline; animation: sim_dance_timeline_anim }
    Timeline {
        id: sim_run_timeline
        objectName: "sim_run"
        property real framesPerSecond: 1000
        startFrame: 0
        endFrame: 1520
        currentFrame: 0
        enabled: false  // sampled by the blend tree below instead
        KeyframeGroup {
            target: mixamorig_Head
            property: "rotation"
            keyframeSource: "animations/mixamorig_Head_rotation_simRun.qad"
        }
        KeyframeGroup {
            target: mixamorig_HeadTop_End
            property: "rotation"
            keyframeSource: "animations/mixamorig_HeadTop_End_rotation_simRun.qad"
        }
        KeyframeGroup {
            target: mixamorig_Hips
            property: "position"
            keyframeSource: "animations/mixamorig_Hips_position_simRun.qad"
        }
        KeyframeGroup {
            target: mixamorig_Hips
            property: "rotation"
            keyframeSource: "animations/mixamorig_Hips_rotation_simRun.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftArm_rotation_simRun.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftFoot
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftFoot_rotation_simRun.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftForeArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftForeArm_rotation_simRun.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHand
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHand_rotation_simRun.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex1_rotation_simRun.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex2_rotation_simRun.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex3_rotation_simRun.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex4_rotation_simRun.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle1_rotation_simRun.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle2_rotation_simRun.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle3_rotation_simRun.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle4_rotation_simRun.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky1_rotation_simRun.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky2_rotation_simRun.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky3_rotation_simRun.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky4_rotation_simRun.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing1_rotation_simRun.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing2_rotation_simRun.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing3_rotation_simRun.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing4_rotation_simRun.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb1_rotation_simRun.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb2_rotation_simRun.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb3_rotation_simRun.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb4_rotation_simRun.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftLeg_rotation_simRun.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftShoulder
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftShoulder_rotation_simRun.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftToe_End
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftToe_End_rotation_simRun.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftToeBase
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftToeBase_rotation_simRun.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftUpLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftUpLeg_rotation_simRun.qad"
        }
        KeyframeGroup {
            target: mixamorig_Neck
            property: "rotation"
            keyframeSource: "animations/mixamorig_Neck_rotation_simRun.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightArm_rotation_simRun.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightFoot
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightFoot_rotation_simRun.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightForeArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightForeArm_rotation_simRun.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHand
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHand_rotation_simRun.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex1_rotation_simRun.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex2_rotation_simRun.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex3_rotation_simRun.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex4_rotation_simRun.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle1_rotation_simRun.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle2_rotation_simRun.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle3_rotation_simRun.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle4_rotation_simRun.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky1_rotation_simRun.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky2_rotation_simRun.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky3_rotation_simRun.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky4_rotation_simRun.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing1_rotation_simRun.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing2_rotation_simRun.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing3_rotation_simRun.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing4_rotation_simRun.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb1_rotation_simRun.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb2_rotation_simRun.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb3_rotation_simRun.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb4_rotation_simRun.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightLeg_rotation_simRun.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightShoulder
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightShoulder_rotation_simRun.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightToe_End
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightToe_End_rotation_simRun.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightToeBase
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightToeBase_rotation_simRun.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightUpLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightUpLeg_rotation_simRun.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine1
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine1_rotation_simRun.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine2
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine2_rotation_simRun.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine_rotation_simRun.qad"
        }
    }
    TimelineAnimation {
        id: sim_run_timeline_anim
        duration: 1520 / node.tempo
        from: 0
        to: 1520
        running: false
        loops: Animation.Infinite
    }
    TimelineAnimationNode { id: clip_sim_run_timeline; timeline: sim_run_timeline; animation: sim_run_timeline_anim }
    Timeline {
        id: sim_walk_timeline
        objectName: "sim_walk"
        property real framesPerSecond: 1000
        startFrame: 0
        endFrame: 1960
        currentFrame: 0
        enabled: false  // sampled by the blend tree below instead
        KeyframeGroup {
            target: mixamorig_Head
            property: "rotation"
            keyframeSource: "animations/mixamorig_Head_rotation_simWalk.qad"
        }
        KeyframeGroup {
            target: mixamorig_HeadTop_End
            property: "rotation"
            keyframeSource: "animations/mixamorig_HeadTop_End_rotation_simWalk.qad"
        }
        KeyframeGroup {
            target: mixamorig_Hips
            property: "position"
            keyframeSource: "animations/mixamorig_Hips_position_simWalk.qad"
        }
        KeyframeGroup {
            target: mixamorig_Hips
            property: "rotation"
            keyframeSource: "animations/mixamorig_Hips_rotation_simWalk.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftArm_rotation_simWalk.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftFoot
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftFoot_rotation_simWalk.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftForeArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftForeArm_rotation_simWalk.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHand
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHand_rotation_simWalk.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex1_rotation_simWalk.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex2_rotation_simWalk.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex3_rotation_simWalk.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex4_rotation_simWalk.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle1_rotation_simWalk.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle2_rotation_simWalk.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle3_rotation_simWalk.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle4_rotation_simWalk.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky1_rotation_simWalk.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky2_rotation_simWalk.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky3_rotation_simWalk.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky4_rotation_simWalk.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing1_rotation_simWalk.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing2_rotation_simWalk.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing3_rotation_simWalk.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing4_rotation_simWalk.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb1_rotation_simWalk.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb2_rotation_simWalk.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb3_rotation_simWalk.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb4_rotation_simWalk.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftLeg_rotation_simWalk.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftShoulder
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftShoulder_rotation_simWalk.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftToe_End
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftToe_End_rotation_simWalk.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftToeBase
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftToeBase_rotation_simWalk.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftUpLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftUpLeg_rotation_simWalk.qad"
        }
        KeyframeGroup {
            target: mixamorig_Neck
            property: "rotation"
            keyframeSource: "animations/mixamorig_Neck_rotation_simWalk.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightArm_rotation_simWalk.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightFoot
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightFoot_rotation_simWalk.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightForeArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightForeArm_rotation_simWalk.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHand
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHand_rotation_simWalk.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex1_rotation_simWalk.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex2_rotation_simWalk.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex3_rotation_simWalk.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex4_rotation_simWalk.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle1_rotation_simWalk.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle2_rotation_simWalk.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle3_rotation_simWalk.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle4_rotation_simWalk.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky1_rotation_simWalk.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky2_rotation_simWalk.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky3_rotation_simWalk.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky4_rotation_simWalk.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing1_rotation_simWalk.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing2_rotation_simWalk.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing3_rotation_simWalk.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing4_rotation_simWalk.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb1_rotation_simWalk.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb2_rotation_simWalk.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb3_rotation_simWalk.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb4_rotation_simWalk.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightLeg_rotation_simWalk.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightShoulder
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightShoulder_rotation_simWalk.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightToe_End
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightToe_End_rotation_simWalk.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightToeBase
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightToeBase_rotation_simWalk.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightUpLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightUpLeg_rotation_simWalk.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine1
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine1_rotation_simWalk.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine2
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine2_rotation_simWalk.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine_rotation_simWalk.qad"
        }
    }
    TimelineAnimation {
        id: sim_walk_timeline_anim
        duration: 1960 / node.tempo
        from: 0
        to: 1960
        running: false
        loops: Animation.Infinite
    }
    TimelineAnimationNode { id: clip_sim_walk_timeline; timeline: sim_walk_timeline; animation: sim_walk_timeline_anim }
    Timeline {
        id: sim_turn_left_timeline
        objectName: "sim_turn_left"
        property real framesPerSecond: 1000
        startFrame: 0
        endFrame: 2440
        currentFrame: 0
        enabled: false  // sampled by the blend tree below instead
        KeyframeGroup {
            target: mixamorig_Head
            property: "rotation"
            keyframeSource: "animations/mixamorig_Head_rotation_simTurnLeft.qad"
        }
        KeyframeGroup {
            target: mixamorig_HeadTop_End
            property: "rotation"
            keyframeSource: "animations/mixamorig_HeadTop_End_rotation_simTurnLeft.qad"
        }
        KeyframeGroup {
            target: mixamorig_Hips
            property: "position"
            keyframeSource: "animations/mixamorig_Hips_position_simTurnLeft.qad"
        }
        KeyframeGroup {
            target: mixamorig_Hips
            property: "rotation"
            keyframeSource: "animations/mixamorig_Hips_rotation_simTurnLeft.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftArm_rotation_simTurnLeft.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftFoot
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftFoot_rotation_simTurnLeft.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftForeArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftForeArm_rotation_simTurnLeft.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHand
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHand_rotation_simTurnLeft.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex1_rotation_simTurnLeft.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex2_rotation_simTurnLeft.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex3_rotation_simTurnLeft.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex4_rotation_simTurnLeft.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle1_rotation_simTurnLeft.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle2_rotation_simTurnLeft.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle3_rotation_simTurnLeft.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle4_rotation_simTurnLeft.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky1_rotation_simTurnLeft.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky2_rotation_simTurnLeft.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky3_rotation_simTurnLeft.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky4_rotation_simTurnLeft.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing1_rotation_simTurnLeft.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing2_rotation_simTurnLeft.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing3_rotation_simTurnLeft.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing4_rotation_simTurnLeft.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb1_rotation_simTurnLeft.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb2_rotation_simTurnLeft.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb3_rotation_simTurnLeft.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb4_rotation_simTurnLeft.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftLeg_rotation_simTurnLeft.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftShoulder
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftShoulder_rotation_simTurnLeft.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftToe_End
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftToe_End_rotation_simTurnLeft.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftToeBase
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftToeBase_rotation_simTurnLeft.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftUpLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftUpLeg_rotation_simTurnLeft.qad"
        }
        KeyframeGroup {
            target: mixamorig_Neck
            property: "rotation"
            keyframeSource: "animations/mixamorig_Neck_rotation_simTurnLeft.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightArm_rotation_simTurnLeft.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightFoot
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightFoot_rotation_simTurnLeft.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightForeArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightForeArm_rotation_simTurnLeft.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHand
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHand_rotation_simTurnLeft.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex1_rotation_simTurnLeft.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex2_rotation_simTurnLeft.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex3_rotation_simTurnLeft.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex4_rotation_simTurnLeft.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle1_rotation_simTurnLeft.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle2_rotation_simTurnLeft.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle3_rotation_simTurnLeft.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle4_rotation_simTurnLeft.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky1_rotation_simTurnLeft.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky2_rotation_simTurnLeft.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky3_rotation_simTurnLeft.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky4_rotation_simTurnLeft.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing1_rotation_simTurnLeft.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing2_rotation_simTurnLeft.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing3_rotation_simTurnLeft.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing4_rotation_simTurnLeft.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb1_rotation_simTurnLeft.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb2_rotation_simTurnLeft.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb3_rotation_simTurnLeft.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb4_rotation_simTurnLeft.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightLeg_rotation_simTurnLeft.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightShoulder
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightShoulder_rotation_simTurnLeft.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightToe_End
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightToe_End_rotation_simTurnLeft.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightToeBase
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightToeBase_rotation_simTurnLeft.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightUpLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightUpLeg_rotation_simTurnLeft.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine1
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine1_rotation_simTurnLeft.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine2
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine2_rotation_simTurnLeft.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine_rotation_simTurnLeft.qad"
        }
    }
    TimelineAnimation {
        id: sim_turn_left_timeline_anim
        duration: 2440 / node.tempo
        from: 0
        to: 2440
        running: false
        loops: Animation.Infinite
    }
    TimelineAnimationNode { id: clip_sim_turn_left_timeline; timeline: sim_turn_left_timeline; animation: sim_turn_left_timeline_anim }

    // -- Head look and pace, on top of whatever clip plays (generated) --
    property real lookYaw: 0    // degrees, + toward screen-right
    property real lookPitch: 0  // degrees, + up
    property real lookRoll: 0   // degrees, + tilts toward screen-right
    property real tempo: 1.0    // clip speed: her mood's pace
    readonly property quaternion _lookRotation: Quaternion.fromAxesAndAngles(
        Qt.vector3d(0.00000, 1.00000, -0.00000), lookYaw, Qt.vector3d(-1.00000, -0.00000, -0.00000), lookPitch, Qt.vector3d(0.00000, 0.00000, 1.00000), -lookRoll)
    // -- Posture: her feeling in her whole body, on top of whatever clip plays (generated) --
    property real postureSpine: 0      // degrees: chest up +, curled -
    property real postureShoulders: 0  // degrees: raised +, dropped -
    property real postureArmsIn: 0     // degrees: arms drawn toward the body +
    Behavior on postureSpine { SmoothedAnimation { velocity: 12 } }
    Behavior on postureShoulders { SmoothedAnimation { velocity: 12 } }
    Behavior on postureArmsIn { SmoothedAnimation { velocity: 15 } }
    // talking gestures (nikki/avatar/talk_gestures.py), degrees; fast easing smooths the tick
    property real gestureFwdL: 0
    property real gestureFwdR: 0
    property real gestureLiftL: 0
    property real gestureLiftR: 0
    property real gestureInL: 0
    property real gestureInR: 0
    property real gestureOpen: 0
    property real gestureShrug: 0
    Behavior on gestureFwdL { SmoothedAnimation { velocity: 260 } }
    Behavior on gestureFwdR { SmoothedAnimation { velocity: 260 } }
    Behavior on gestureLiftL { SmoothedAnimation { velocity: 260 } }
    Behavior on gestureLiftR { SmoothedAnimation { velocity: 260 } }
    Behavior on gestureInL { SmoothedAnimation { velocity: 260 } }
    Behavior on gestureInR { SmoothedAnimation { velocity: 260 } }
    Behavior on gestureOpen { SmoothedAnimation { velocity: 260 } }
    Behavior on gestureShrug { SmoothedAnimation { velocity: 260 } }
    readonly property quaternion _posture_spine: Quaternion.fromAxisAndAngle(Qt.vector3d(-1.00000, 0.00000, 0.00000), postureSpine)
    readonly property quaternion _posture_l_shoulder: Quaternion.fromAxisAndAngle(Qt.vector3d(0.00000, -0.00566, 0.99999), (postureShoulders + gestureShrug))
    readonly property quaternion _posture_r_shoulder: Quaternion.fromAxisAndAngle(Qt.vector3d(0.00000, -0.00566, 0.99999), -(postureShoulders + gestureShrug))
    readonly property quaternion _posture_l_arm: Quaternion.fromAxisAndAngle(Qt.vector3d(-0.99997, -0.00307, 0.00696), -(postureArmsIn - gestureOpen + gestureInL)) .times(Quaternion.fromAxisAndAngle(Qt.vector3d(0.00509, -0.94990, 0.31250), (gestureFwdL - postureSpine)))
    readonly property quaternion _posture_r_arm: Quaternion.fromAxisAndAngle(Qt.vector3d(0.99998, 0.00307, 0.00494), (postureArmsIn - gestureOpen + gestureInR)) .times(Quaternion.fromAxisAndAngle(Qt.vector3d(-0.00137, 0.94990, -0.31254), (gestureFwdR - postureSpine)))
    readonly property quaternion _posture_l_forearm: Quaternion.fromAxisAndAngle(Qt.vector3d(-0.01077, -0.01752, -0.99979), -gestureLiftL)
    readonly property quaternion _posture_r_forearm: Quaternion.fromAxisAndAngle(Qt.vector3d(0.00732, -0.01753, -0.99982), gestureLiftR)

    // -- Crossfade between actions (generated by scripts/blend_3d_models.py) --
    readonly property var _clips: ({
        "Jump": clip_cheer_timeline,
        "SambaDance": clip_dance_timeline,
        "SitIdle": clip_sit_timeline,
        "agree": clip_happy_timeline,
        "apology": clip_apology_timeline,
        "bounce": clip_jump_timeline,
        "bow": clip_bow_timeline,
        "celebrate": clip_celebrate_timeline,
        "cheer": clip_cheer_timeline,
        "dance": clip_dance_timeline,
        "happy": clip_happy_timeline,
        "headShake": clip_shy_timeline,
        "idle": clip_idle_timeline,
        "jump": clip_jump_timeline,
        "listen": clip_idle_timeline,
        "perch": clip_perch_timeline,
        "pose": clip_pose_timeline,
        "proud": clip_proud_timeline,
        "run": clip_run_timeline,
        "sad_pose": clip_pose_timeline,
        "shrug": clip_shrug_timeline,
        "shy": clip_shy_timeline,
        "sim_balance": clip_sim_balance_timeline,
        "sim_dance": clip_sim_dance_timeline,
        "sim_jump": clip_sim_jump_timeline,
        "sim_land_hard": clip_sim_land_hard_timeline,
        "sim_land_soft": clip_sim_land_soft_timeline,
        "sim_run": clip_sim_run_timeline,
        "sim_stumble_back": clip_sim_stumble_back_timeline,
        "sim_stumble_side": clip_sim_stumble_side_timeline,
        "sim_turn_left": clip_sim_turn_left_timeline,
        "sim_walk": clip_sim_walk_timeline,
        "sit": clip_sit_timeline,
        "sit_sleep": clip_sit_sleep_timeline,
        "sitting": clip_sit_timeline,
        "sneak_pose": clip_surprise_timeline,
        "stand": clip_idle_timeline,
        "stretch": clip_stretch_timeline,
        "sulk": clip_sulk_timeline,
        "surprise": clip_surprise_timeline,
        "talk": clip_talk_timeline,
        "tease": clip_tilt_head_timeline,
        "thank_you": clip_thank_you_timeline,
        "thoughtful": clip_thoughtful_timeline,
        "tilt_head": clip_tilt_head_timeline,
        "walk": clip_walk_timeline,
        "walk_start": clip_walk_start_timeline,
        "walk_stop": clip_walk_stop_timeline,
        "wave": clip_wave_timeline
    })
    readonly property var _seatedClips: [clip_sit_sleep_timeline, clip_sit_timeline]
    property var _from: null
    property var _to: clip_idle_timeline
    property real _mix: 1.0

    BlendAnimationNode {
        source1: node._from ? node._from : node._to
        source2: node._to
        weight: node._mix
        outputEnabled: true
    }
    NumberAnimation {
        id: _fade
        target: node
        property: "_mix"
        from: 0
        to: 1
        duration: 300
        easing.type: Easing.InOutQuad
        onFinished: {
            if (node._from && node._from !== node._to)
                node._from.animation.stop();
            node._from = null;
        }
    }
    onCurrentActionChanged: _play(currentAction)

    function _play(action) {
        var next = _clips[action] || _clips["idle"];
        if (next === _to)
            return;
        if (_from && _from !== next)
            _from.animation.stop();  // a third action mid-fade: drop the oldest
        _from = _to;
        _to = next;
        if (!next.animation.running)
            next.animation.restart();
        _fade.duration = (_seatedClips.indexOf(_from) >= 0 || _seatedClips.indexOf(next) >= 0) ? 900 : 300;
        _mix = 0;
        _fade.restart();
    }
}

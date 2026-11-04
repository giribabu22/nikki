import QtQuick
import QtQuick3D

import QtQuick.Timeline

Node {
    id: node

    // Resources
    PrincipledMaterial {
        id: beta_Joints_MAT_material
        objectName: "Beta_Joints_MAT"
        baseColor: "#ff55201a"
        metalness: 0.5
        roughness: 0.858578622341156
        cullMode: PrincipledMaterial.NoCulling
        alphaMode: PrincipledMaterial.Opaque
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
            mixamorig_LeftEye,
            mixamorig_RightEye,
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
            mixamorig_RightHandPinky1,
            mixamorig_RightHandPinky2,
            mixamorig_RightHandPinky3,
            mixamorig_RightHandPinky4,
            mixamorig_RightHandRing1,
            mixamorig_RightHandRing2,
            mixamorig_RightHandRing3,
            mixamorig_RightHandRing4,
            mixamorig_RightHandMiddle1,
            mixamorig_RightHandMiddle2,
            mixamorig_RightHandMiddle3,
            mixamorig_RightHandMiddle4,
            mixamorig_RightHandIndex1,
            mixamorig_RightHandIndex2,
            mixamorig_RightHandIndex3,
            mixamorig_RightHandIndex4,
            mixamorig_RightHandThumb1,
            mixamorig_RightHandThumb2,
            mixamorig_RightHandThumb3,
            mixamorig_RightHandThumb4,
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
            Qt.matrix4x4(100, 0, 0, 0, 0, 100, 1.19209e-05, -103.991, 0, -1.58054e-05, 100, -2.07608, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, -9.23415e-06, 0, 100, 1.26562e-05, -114.173, 0, -1.65407e-05, 100, -2.2076, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, -9.48609e-06, 0, 100, 1.13609e-05, -124.257, 0, -1.52454e-05, 100, -1.20679, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, -9.83184e-06, 0, 100, 1.30987e-05, -133.357, 0, -1.69831e-05, 100, 0.166625, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, -1.04653e-05, 0, 100, 1.06569e-05, -150.028, 0, -1.45414e-05, 100, 2.68279, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, -1.0041e-05, 0, 100, 1.23853e-05, -159.646, 0, -1.62698e-05, 100, 0.997784, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, -9.39018e-06, 0, 100, 1.23853e-05, -177.461, 0, -1.62698e-05, 100, -1.5872, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, -3.06757, 0, 100, 1.92988e-05, -166.056, 0, -2.31832e-05, 100, -8.28576, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, 3.06754, 0, 100, 1.92988e-05, -166.056, 0, -2.31832e-05, 100, -8.28575, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, -4.57046, 0, 100, 1.08988e-05, -144.303, 0, -1.47832e-05, 100, 2.79461, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, -15.1628, 0, 100, 1.34678e-05, -143.778, 0, -1.73523e-05, 100, 5.02673, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, -43.0043, 0, 100, 1.29477e-05, -143.778, 0, -1.68322e-05, 100, 5.02669, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, -71.3332, 0, 100, 1.35017e-05, -143.778, 0, -1.73862e-05, 100, 5.02666, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, -73.7993, 0, 100, 1.35017e-05, -142.203, 0, -1.73862e-05, 100, 2.34424, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, -77.0291, 0, 100, 1.00206e-05, -140.338, 0, -1.39051e-05, 100, 0.479558, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, -79.6817, 0, 100, 1.47448e-05, -138.807, 0, -1.86293e-05, 100, -1.05191, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, -81.6363, 0, 100, 1.47448e-05, -137.678, 0, -1.86293e-05, 100, -2.1804, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, -80.4425, 0, 100, 1.35017e-05, -143.261, 0, -1.73862e-05, 100, 2.76658, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, -84.1189, 0, 100, 1.26547e-05, -143.261, 0, -1.65392e-05, 100, 2.76655, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, -87.002, 0, 100, 1.60442e-05, -143.261, 0, -1.99287e-05, 100, 2.7666, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, -89.3947, 0, 100, 1.60442e-05, -143.261, 0, -1.99287e-05, 100, 2.76657, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, -80.8666, 0, 100, 9.0092e-06, -143.778, 0, -1.28937e-05, 100, 5.02664, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, -84.5648, 0, 100, 1.22744e-05, -143.778, 0, -1.61589e-05, 100, 5.02662, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, -87.5157, 0, 100, 1.29416e-05, -143.778, 0, -1.68261e-05, 100, 5.02661, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, -90.3496, 0, 100, 1.29417e-05, -143.778, 0, -1.68261e-05, 100, 5.02662, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, -80.4377, 0, 100, 9.72208e-06, -143.734, 0, -1.36066e-05, 100, 6.89174, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, -83.5917, 0, 100, 1.23473e-05, -143.734, 0, -1.62318e-05, 100, 6.89173, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, -86.5294, 0, 100, 1.41267e-05, -143.734, 0, -1.80112e-05, 100, 6.89174, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, -89.1769, 0, 100, 1.41267e-05, -143.734, 0, -1.80112e-05, 100, 6.89174, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, -79.411, 0, 100, 2.6747e-05, -143.289, 0, -3.06315e-05, 100, 8.83274, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, -83.011, 0, 100, 4.12233e-05, -143.289, 0, -4.51078e-05, 100, 8.83279, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, -85.1252, 0, 100, 4.43863e-05, -143.289, 0, -4.82708e-05, 100, 8.8328, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, -87.1009, 0, 100, 4.43863e-05, -143.289, 0, -4.82708e-05, 100, 8.83284, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, 4.56996, 0, 100, 1.08989e-05, -144.303, 0, -1.47833e-05, 100, 2.79464, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, 15.1628, 0, 100, 1.34679e-05, -143.778, 0, -1.73524e-05, 100, 5.02674, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, 43.0043, 0, 100, 1.29477e-05, -143.778, 0, -1.68322e-05, 100, 5.02673, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, 71.3332, 0, 100, 1.3504e-05, -143.778, 0, -1.73885e-05, 100, 5.02667, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, 79.4098, 0, 100, 2.67493e-05, -143.289, 0, -3.06338e-05, 100, 8.8327, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, 83.0099, 0, 100, 4.12232e-05, -143.289, 0, -4.51077e-05, 100, 8.83267, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, 85.1241, 0, 100, 4.43862e-05, -143.289, 0, -4.82707e-05, 100, 8.83266, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, 87.0998, 0, 100, 4.43863e-05, -143.289, 0, -4.82708e-05, 100, 8.83266, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, 80.4368, 0, 100, 9.72441e-06, -143.734, 0, -1.36089e-05, 100, 6.89174, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, 83.5908, 0, 100, 1.23473e-05, -143.734, 0, -1.62318e-05, 100, 6.8917, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, 86.5285, 0, 100, 1.41268e-05, -143.734, 0, -1.80113e-05, 100, 6.89174, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, 89.1759, 0, 100, 1.41267e-05, -143.734, 0, -1.80112e-05, 100, 6.89174, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, 80.8657, 0, 100, 9.00919e-06, -143.778, 0, -1.28937e-05, 100, 5.02665, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, 84.5639, 0, 100, 1.22744e-05, -143.778, 0, -1.61589e-05, 100, 5.02668, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, 87.5148, 0, 100, 1.29417e-05, -143.778, 0, -1.68261e-05, 100, 5.02668, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, 90.3487, 0, 100, 1.29417e-05, -143.778, 0, -1.68261e-05, 100, 5.02662, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, 80.4414, 0, 100, 1.3504e-05, -143.261, 0, -1.73885e-05, 100, 2.76656, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, 84.1178, 0, 100, 1.26547e-05, -143.261, 0, -1.65391e-05, 100, 2.76652, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, 87.0009, 0, 100, 1.60442e-05, -143.261, 0, -1.99287e-05, 100, 2.76649, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, 89.3936, 0, 100, 1.60442e-05, -143.261, 0, -1.99287e-05, 100, 2.76646, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, 73.798, 0, 100, 1.3504e-05, -142.205, 0, -1.73885e-05, 100, 2.34405, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, 77.0277, 0, 100, 1.3504e-05, -140.34, 0, -1.73885e-05, 100, 0.479329, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, 79.6803, 0, 100, 8.77978e-06, -138.809, 0, -1.26643e-05, 100, -1.05212, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, 81.6349, 0, 100, 1.3504e-05, -137.681, 0, -1.73885e-05, 100, -2.18062, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, -8.20778, 0, 100, 1.24583e-05, -97.2398, 0, -1.63427e-05, 100, -0.476521, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, -8.20778, 0, 100, 1.22575e-05, -52.8693, 0, -1.61419e-05, 100, -0.761164, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, -8.20778, 0, 100, 1.22575e-05, -8.4414, 0, -1.61419e-05, 100, 2.22103, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, -8.20778, 0, 100, 1.22575e-05, 0.287263, 0, -1.61419e-05, 100, -8.48953, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, -8.20778, 0, 100, 1.22575e-05, 0.287942, 0, -1.61419e-05, 100, -17.7677, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, 8.2078, 0, 100, 1.24583e-05, -97.2398, 0, -1.63427e-05, 100, -0.476517, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, 8.2078, 0, 100, 1.22575e-05, -52.8693, 0, -1.61419e-05, 100, -0.762674, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, 8.2078, 0, 100, 1.22575e-05, -8.44155, 0, -1.61419e-05, 100, 2.22112, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, 8.2078, 0, 100, 1.22575e-05, 0.287118, 0, -1.61419e-05, 100, -8.48945, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, 8.2078, 0, 100, 1.22575e-05, 0.287796, 0, -1.61419e-05, 100, -17.7676, 0, 0, 0, 1)
        ]
    }
    PrincipledMaterial {
        id: asdf1_Beta_HighLimbsGeoSG2_material
        objectName: "asdf1:Beta_HighLimbsGeoSG2"
        baseColor: "#ffd54d43"
        roughness: 0.8082915544509888
        cullMode: PrincipledMaterial.NoCulling
        alphaMode: PrincipledMaterial.Opaque
    }
    Skin {
        id: skin9
        joints: [
            mixamorig_Hips,
            mixamorig_Spine,
            mixamorig_Spine1,
            mixamorig_Spine2,
            mixamorig_Neck,
            mixamorig_Head,
            mixamorig_HeadTop_End,
            mixamorig_LeftEye,
            mixamorig_RightEye,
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
            mixamorig_RightHandPinky1,
            mixamorig_RightHandPinky2,
            mixamorig_RightHandPinky3,
            mixamorig_RightHandPinky4,
            mixamorig_RightHandRing1,
            mixamorig_RightHandRing2,
            mixamorig_RightHandRing3,
            mixamorig_RightHandRing4,
            mixamorig_RightHandMiddle1,
            mixamorig_RightHandMiddle2,
            mixamorig_RightHandMiddle3,
            mixamorig_RightHandMiddle4,
            mixamorig_RightHandIndex1,
            mixamorig_RightHandIndex2,
            mixamorig_RightHandIndex3,
            mixamorig_RightHandIndex4,
            mixamorig_RightHandThumb1,
            mixamorig_RightHandThumb2,
            mixamorig_RightHandThumb3,
            mixamorig_RightHandThumb4,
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
            Qt.matrix4x4(100, 0, 0, 0, 0, 100, 1.19209e-05, -103.991, 0, -1.58054e-05, 100, -2.07608, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, -9.23415e-06, 0, 100, 1.26562e-05, -114.173, 0, -1.65407e-05, 100, -2.2076, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, -9.48609e-06, 0, 100, 1.13609e-05, -124.257, 0, -1.52454e-05, 100, -1.20679, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, -9.83184e-06, 0, 100, 1.30987e-05, -133.357, 0, -1.69831e-05, 100, 0.166625, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, -1.04653e-05, 0, 100, 1.06569e-05, -150.028, 0, -1.45414e-05, 100, 2.68279, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, -1.0041e-05, 0, 100, 1.23853e-05, -159.646, 0, -1.62698e-05, 100, 0.997784, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, -9.39018e-06, 0, 100, 1.23853e-05, -177.461, 0, -1.62698e-05, 100, -1.5872, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, -3.06757, 0, 100, 1.92988e-05, -166.056, 0, -2.31832e-05, 100, -8.28576, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, 3.06754, 0, 100, 1.92988e-05, -166.056, 0, -2.31832e-05, 100, -8.28575, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, -4.57046, 0, 100, 1.08988e-05, -144.303, 0, -1.47832e-05, 100, 2.79461, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, -15.1628, 0, 100, 1.34678e-05, -143.778, 0, -1.73523e-05, 100, 5.02673, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, -43.0043, 0, 100, 1.29477e-05, -143.778, 0, -1.68322e-05, 100, 5.02669, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, -71.3332, 0, 100, 1.35017e-05, -143.778, 0, -1.73862e-05, 100, 5.02666, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, -73.7993, 0, 100, 1.35017e-05, -142.203, 0, -1.73862e-05, 100, 2.34424, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, -77.0291, 0, 100, 1.00206e-05, -140.338, 0, -1.39051e-05, 100, 0.479558, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, -79.6817, 0, 100, 1.47448e-05, -138.807, 0, -1.86293e-05, 100, -1.05191, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, -81.6363, 0, 100, 1.47448e-05, -137.678, 0, -1.86293e-05, 100, -2.1804, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, -80.4425, 0, 100, 1.35017e-05, -143.261, 0, -1.73862e-05, 100, 2.76658, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, -84.1189, 0, 100, 1.26547e-05, -143.261, 0, -1.65392e-05, 100, 2.76655, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, -87.002, 0, 100, 1.60442e-05, -143.261, 0, -1.99287e-05, 100, 2.7666, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, -89.3947, 0, 100, 1.60442e-05, -143.261, 0, -1.99287e-05, 100, 2.76657, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, -80.8666, 0, 100, 9.0092e-06, -143.778, 0, -1.28937e-05, 100, 5.02664, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, -84.5648, 0, 100, 1.22744e-05, -143.778, 0, -1.61589e-05, 100, 5.02662, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, -87.5157, 0, 100, 1.29416e-05, -143.778, 0, -1.68261e-05, 100, 5.02661, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, -90.3496, 0, 100, 1.29417e-05, -143.778, 0, -1.68261e-05, 100, 5.02662, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, -80.4377, 0, 100, 9.72208e-06, -143.734, 0, -1.36066e-05, 100, 6.89174, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, -83.5917, 0, 100, 1.23473e-05, -143.734, 0, -1.62318e-05, 100, 6.89173, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, -86.5294, 0, 100, 1.41267e-05, -143.734, 0, -1.80112e-05, 100, 6.89174, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, -89.1769, 0, 100, 1.41267e-05, -143.734, 0, -1.80112e-05, 100, 6.89174, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, -79.411, 0, 100, 2.6747e-05, -143.289, 0, -3.06315e-05, 100, 8.83274, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, -83.011, 0, 100, 4.12233e-05, -143.289, 0, -4.51078e-05, 100, 8.83279, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, -85.1252, 0, 100, 4.43863e-05, -143.289, 0, -4.82708e-05, 100, 8.8328, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, -87.1009, 0, 100, 4.43863e-05, -143.289, 0, -4.82708e-05, 100, 8.83284, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, 4.56996, 0, 100, 1.08989e-05, -144.303, 0, -1.47833e-05, 100, 2.79464, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, 15.1628, 0, 100, 1.34679e-05, -143.778, 0, -1.73524e-05, 100, 5.02674, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, 43.0043, 0, 100, 1.29477e-05, -143.778, 0, -1.68322e-05, 100, 5.02673, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, 71.3332, 0, 100, 1.3504e-05, -143.778, 0, -1.73885e-05, 100, 5.02667, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, 79.4098, 0, 100, 2.67493e-05, -143.289, 0, -3.06338e-05, 100, 8.8327, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, 83.0099, 0, 100, 4.12232e-05, -143.289, 0, -4.51077e-05, 100, 8.83267, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, 85.1241, 0, 100, 4.43862e-05, -143.289, 0, -4.82707e-05, 100, 8.83266, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, 87.0998, 0, 100, 4.43863e-05, -143.289, 0, -4.82708e-05, 100, 8.83266, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, 80.4368, 0, 100, 9.72441e-06, -143.734, 0, -1.36089e-05, 100, 6.89174, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, 83.5908, 0, 100, 1.23473e-05, -143.734, 0, -1.62318e-05, 100, 6.8917, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, 86.5285, 0, 100, 1.41268e-05, -143.734, 0, -1.80113e-05, 100, 6.89174, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, 89.1759, 0, 100, 1.41267e-05, -143.734, 0, -1.80112e-05, 100, 6.89174, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, 80.8657, 0, 100, 9.00919e-06, -143.778, 0, -1.28937e-05, 100, 5.02665, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, 84.5639, 0, 100, 1.22744e-05, -143.778, 0, -1.61589e-05, 100, 5.02668, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, 87.5148, 0, 100, 1.29417e-05, -143.778, 0, -1.68261e-05, 100, 5.02668, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, 90.3487, 0, 100, 1.29417e-05, -143.778, 0, -1.68261e-05, 100, 5.02662, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, 80.4414, 0, 100, 1.3504e-05, -143.261, 0, -1.73885e-05, 100, 2.76656, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, 84.1178, 0, 100, 1.26547e-05, -143.261, 0, -1.65391e-05, 100, 2.76652, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, 87.0009, 0, 100, 1.60442e-05, -143.261, 0, -1.99287e-05, 100, 2.76649, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, 89.3936, 0, 100, 1.60442e-05, -143.261, 0, -1.99287e-05, 100, 2.76646, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, 73.798, 0, 100, 1.3504e-05, -142.205, 0, -1.73885e-05, 100, 2.34405, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, 77.0277, 0, 100, 1.3504e-05, -140.34, 0, -1.73885e-05, 100, 0.479329, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, 79.6803, 0, 100, 8.77978e-06, -138.809, 0, -1.26643e-05, 100, -1.05212, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, 81.6349, 0, 100, 1.3504e-05, -137.681, 0, -1.73885e-05, 100, -2.18062, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, -8.20778, 0, 100, 1.24583e-05, -97.2398, 0, -1.63427e-05, 100, -0.476521, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, -8.20778, 0, 100, 1.22575e-05, -52.8693, 0, -1.61419e-05, 100, -0.761164, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, -8.20778, 0, 100, 1.22575e-05, -8.4414, 0, -1.61419e-05, 100, 2.22103, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, -8.20778, 0, 100, 1.22575e-05, 0.287263, 0, -1.61419e-05, 100, -8.48953, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, -8.20778, 0, 100, 1.22575e-05, 0.287942, 0, -1.61419e-05, 100, -17.7677, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, 8.2078, 0, 100, 1.24583e-05, -97.2398, 0, -1.63427e-05, 100, -0.476517, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, 8.2078, 0, 100, 1.22575e-05, -52.8693, 0, -1.61419e-05, 100, -0.762674, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, 8.2078, 0, 100, 1.22575e-05, -8.44155, 0, -1.61419e-05, 100, 2.22112, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, 8.2078, 0, 100, 1.22575e-05, 0.287118, 0, -1.61419e-05, 100, -8.48945, 0, 0, 0, 1),
            Qt.matrix4x4(100, 0, 0, 8.2078, 0, 100, 1.22575e-05, 0.287796, 0, -1.61419e-05, 100, -17.7676, 0, 0, 0, 1)
        ]
    }

    // Nodes:
    Node {
        id: armature
        objectName: "Armature"
        scale: Qt.vector3d(0.01, 0.01, 0.01)
        Model {
            id: beta_Joints
            objectName: "Beta_Joints"
            source: "meshes/mesh_mesh.mesh"
            skin: skin
            materials: [
                beta_Joints_MAT_material
            ]
        }
        Model {
            id: beta_Surface
            objectName: "Beta_Surface"
            source: "meshes/mesh_001_mesh.mesh"
            skin: skin9
            materials: [
                asdf1_Beta_HighLimbsGeoSG2_material
            ]
        }
        Node {
            id: mixamorig_Hips
            objectName: "mixamorig:Hips"
            position: Qt.vector3d(0, 103.991, 2.07609)
            rotation: Qt.quaternion(1, 6.93158e-08, 0, 0)
            scale: Qt.vector3d(1, 1, 1)
            Node {
                id: mixamorig_Spine
                objectName: "mixamorig:Spine"
                position: Qt.vector3d(9.23415e-06, 10.1816, 0.131521)
                rotation: Qt.quaternion(1, 3.6764e-09, 0, 0)
                Node {
                    id: mixamorig_Spine1
                    objectName: "mixamorig:Spine1"
                    position: Qt.vector3d(2.51941e-07, 10.0835, -1.0008)
                    rotation: Qt.quaternion(1, -6.4766e-09, 0, 0)
                    Node {
                        id: mixamorig_Spine2
                        objectName: "mixamorig:Spine2"
                        position: Qt.vector3d(3.45751e-07, 9.10002, -1.37342)
                        rotation: Qt.quaternion(1, 8.68884e-09, 0, 0)
                        Node {
                            id: mixamorig_Neck
                            objectName: "mixamorig:Neck"
                            position: Qt.vector3d(6.33461e-07, 16.6717, -2.51617)
                            rotation: Qt.quaternion(1, -1.22086e-08, 0, 0)
                            Node {
                                id: mixamorig_Head
                                objectName: "mixamorig:Head"
                                position: Qt.vector3d(-4.24299e-07, 9.6179, 1.68501)
                                rotation: Qt.quaternion(1, 8.64182e-09, 0, 0)
                                Node {
                                    id: mixamorig_HeadTop_End
                                    objectName: "mixamorig:HeadTop_End"
                                    position: Qt.vector3d(-6.50823e-07, 17.8152, 2.58499)
                                    rotation: Qt.quaternion(1, 7.10543e-15, 0, 0)
                                }
                                Node {
                                    id: mixamorig_LeftEye
                                    objectName: "mixamorig:LeftEye"
                                    position: Qt.vector3d(3.06756, 6.40952, 9.28355)
                                    rotation: Qt.quaternion(1, 3.45673e-08, 0, 0)
                                }
                                Node {
                                    id: mixamorig_RightEye
                                    objectName: "mixamorig:RightEye"
                                    position: Qt.vector3d(-3.06755, 6.40952, 9.28355)
                                    rotation: Qt.quaternion(1, 3.45673e-08, 0, 0)
                                }
                            }
                        }
                        Node {
                            id: mixamorig_LeftShoulder
                            objectName: "mixamorig:LeftShoulder"
                            position: Qt.vector3d(4.57045, 10.946, -2.62799)
                            rotation: Qt.quaternion(1, -1.09995e-08, 0, 0)
                            Node {
                                id: mixamorig_LeftArm
                                objectName: "mixamorig:LeftArm"
                                position: Qt.vector3d(10.5924, -0.524567, -2.23212)
                                rotation: Qt.quaternion(1, 1.28451e-08, 0, 0)
                                Node {
                                    id: mixamorig_LeftForeArm
                                    objectName: "mixamorig:LeftForeArm"
                                    position: Qt.vector3d(27.8415, -7.69709e-05, 3.7517e-05)
                                    rotation: Qt.quaternion(1, -2.60017e-09, 0, 0)
                                    Node {
                                        id: mixamorig_LeftHand
                                        objectName: "mixamorig:LeftHand"
                                        position: Qt.vector3d(28.3288, -6.50836e-07, 3.63573e-05)
                                        rotation: Qt.quaternion(1, 2.76965e-09, 0, 0)
                                        Node {
                                            id: mixamorig_LeftHandThumb1
                                            objectName: "mixamorig:LeftHandThumb1"
                                            position: Qt.vector3d(2.46615, -1.57504, 2.68241)
                                            rotation: Qt.quaternion(1, 7.10543e-15, 0, 0)
                                            Node {
                                                id: mixamorig_LeftHandThumb2
                                                objectName: "mixamorig:LeftHandThumb2"
                                                position: Qt.vector3d(3.22981, -1.86467, 1.86468)
                                                rotation: Qt.quaternion(1, -1.74055e-08, 0, 0)
                                                Node {
                                                    id: mixamorig_LeftHandThumb3
                                                    objectName: "mixamorig:LeftHandThumb3"
                                                    position: Qt.vector3d(2.65257, -1.53148, 1.53147)
                                                    rotation: Qt.quaternion(1, 2.36211e-08, 0, 0)
                                                    Node {
                                                        id: mixamorig_LeftHandThumb4
                                                        objectName: "mixamorig:LeftHandThumb4"
                                                        position: Qt.vector3d(1.95457, -1.12848, 1.12849)
                                                        rotation: Qt.quaternion(1, 7.10543e-15, 0, 0)
                                                    }
                                                }
                                            }
                                        }
                                        Node {
                                            id: mixamorig_LeftHandIndex1
                                            objectName: "mixamorig:LeftHandIndex1"
                                            position: Qt.vector3d(9.10931, -0.517075, 2.26007)
                                            rotation: Qt.quaternion(1, 7.10543e-15, 0, 0)
                                            Node {
                                                id: mixamorig_LeftHandIndex2
                                                objectName: "mixamorig:LeftHandIndex2"
                                                position: Qt.vector3d(3.67641, 1.48853e-05, 2.87366e-05)
                                                rotation: Qt.quaternion(1, -4.23473e-09, 0, 0)
                                                Node {
                                                    id: mixamorig_LeftHandIndex3
                                                    objectName: "mixamorig:LeftHandIndex3"
                                                    position: Qt.vector3d(2.88307, 4.54263e-05, -4.32445e-05)
                                                    rotation: Qt.quaternion(1, 1.69476e-08, 0, 0)
                                                    Node {
                                                        id: mixamorig_LeftHandIndex4
                                                        objectName: "mixamorig:LeftHandIndex4"
                                                        position: Qt.vector3d(2.39273, 4.53325e-05, 3.34388e-05)
                                                        rotation: Qt.quaternion(1, 7.10543e-15, 0, 0)
                                                    }
                                                }
                                            }
                                        }
                                        Node {
                                            id: mixamorig_LeftHandMiddle1
                                            objectName: "mixamorig:LeftHandMiddle1"
                                            position: Qt.vector3d(9.53341, -1.59375e-05, 1.36264e-05)
                                            rotation: Qt.quaternion(1, -2.24624e-08, 0, 0)
                                            Node {
                                                id: mixamorig_LeftHandMiddle2
                                                objectName: "mixamorig:LeftHandMiddle2"
                                                position: Qt.vector3d(3.69823, -4.52857e-07, 1.77014e-05)
                                                rotation: Qt.quaternion(1, 1.6326e-08, 0, 0)
                                                Node {
                                                    id: mixamorig_LeftHandMiddle3
                                                    objectName: "mixamorig:LeftHandMiddle3"
                                                    position: Qt.vector3d(2.95093, -4.63934e-05, 1.72983e-05)
                                                    rotation: Qt.quaternion(1, 3.3361e-09, 0, 0)
                                                    Node {
                                                        id: mixamorig_LeftHandMiddle4
                                                        objectName: "mixamorig:LeftHandMiddle4"
                                                        position: Qt.vector3d(2.8339, -4.64269e-05, -9.41022e-06)
                                                        rotation: Qt.quaternion(1, 1.63425e-13, 0, 0)
                                                    }
                                                }
                                            }
                                        }
                                        Node {
                                            id: mixamorig_LeftHandRing1
                                            objectName: "mixamorig:LeftHandRing1"
                                            position: Qt.vector3d(9.10454, -0.043931, -1.86508)
                                            rotation: Qt.quaternion(1, -1.8898e-08, 0, 0)
                                            Node {
                                                id: mixamorig_LeftHandRing2
                                                objectName: "mixamorig:LeftHandRing2"
                                                position: Qt.vector3d(3.15403, 1.45888e-05, 9.52983e-06)
                                                rotation: Qt.quaternion(1, 1.31263e-08, 0, 0)
                                                Node {
                                                    id: mixamorig_LeftHandRing3
                                                    objectName: "mixamorig:LeftHandRing3"
                                                    position: Qt.vector3d(2.93768, -3.13685e-05, -7.59499e-06)
                                                    rotation: Qt.quaternion(1, 8.897e-09, 0, 0)
                                                    Node {
                                                        id: mixamorig_LeftHandRing4
                                                        objectName: "mixamorig:LeftHandRing4"
                                                        position: Qt.vector3d(2.64745, -4.67499e-05, -6.15841e-07)
                                                        rotation: Qt.quaternion(1, -2.13163e-14, 0, 0)
                                                    }
                                                }
                                            }
                                        }
                                        Node {
                                            id: mixamorig_LeftHandPinky1
                                            objectName: "mixamorig:LeftHandPinky1"
                                            position: Qt.vector3d(8.07779, -0.488649, -3.80607)
                                            rotation: Qt.quaternion(1, 6.62267e-08, 0, 0)
                                            Node {
                                                id: mixamorig_LeftHandPinky2
                                                objectName: "mixamorig:LeftHandPinky2"
                                                position: Qt.vector3d(3.60004, -2.36249e-06, -2.76791e-05)
                                                rotation: Qt.quaternion(1, 7.23815e-08, 0, 0)
                                                Node {
                                                    id: mixamorig_LeftHandPinky3
                                                    objectName: "mixamorig:LeftHandPinky3"
                                                    position: Qt.vector3d(2.11422, 4.21352e-05, -3.59942e-06)
                                                    rotation: Qt.quaternion(1, 1.58148e-08, 0, 0)
                                                    Node {
                                                        id: mixamorig_LeftHandPinky4
                                                        objectName: "mixamorig:LeftHandPinky4"
                                                        position: Qt.vector3d(1.97569, 2.6597e-05, -4.43712e-05)
                                                        rotation: Qt.quaternion(1, 2.13163e-14, 0, 0)
                                                    }
                                                }
                                            }
                                        }
                                    }
                                }
                            }
                        }
                        Node {
                            id: mixamorig_RightShoulder
                            objectName: "mixamorig:RightShoulder"
                            position: Qt.vector3d(-4.56997, 10.9462, -2.62802)
                            rotation: Qt.quaternion(1, -1.0999e-08, 0, 0)
                            Node {
                                id: mixamorig_RightArm
                                objectName: "mixamorig:RightArm"
                                position: Qt.vector3d(-10.5928, -0.524796, -2.2321)
                                rotation: Qt.quaternion(1, 1.28451e-08, 0, 0)
                                Node {
                                    id: mixamorig_RightForeArm
                                    objectName: "mixamorig:RightForeArm"
                                    position: Qt.vector3d(-27.8415, -1.59358e-05, 1.12908e-05)
                                    rotation: Qt.quaternion(1, -2.60066e-09, 0, 0)
                                    Node {
                                        id: mixamorig_RightHand
                                        objectName: "mixamorig:RightHand"
                                        position: Qt.vector3d(-28.3288, 1.4608e-05, 5.59076e-05)
                                        rotation: Qt.quaternion(1, 2.7813e-09, 0, 0)
                                        Node {
                                            id: mixamorig_RightHandPinky1
                                            objectName: "mixamorig:RightHandPinky1"
                                            position: Qt.vector3d(-8.07668, -0.488435, -3.80601)
                                            rotation: Qt.quaternion(1, 6.62267e-08, 0, 0)
                                            Node {
                                                id: mixamorig_RightHandPinky2
                                                objectName: "mixamorig:RightHandPinky2"
                                                position: Qt.vector3d(-3.60004, 4.34137e-05, 4.9565e-05)
                                                rotation: Qt.quaternion(1, 7.23694e-08, 0, 0)
                                                Node {
                                                    id: mixamorig_RightHandPinky3
                                                    objectName: "mixamorig:RightHandPinky3"
                                                    position: Qt.vector3d(-2.11422, 2.68765e-05, 1.45204e-05)
                                                    rotation: Qt.quaternion(1, 1.5815e-08, 0, 0)
                                                    Node {
                                                        id: mixamorig_RightHandPinky4
                                                        objectName: "mixamorig:RightHandPinky4"
                                                        position: Qt.vector3d(-1.97569, -3.92045e-06, -1.45594e-06)
                                                        rotation: Qt.quaternion(1, 2.77112e-13, 0, 0)
                                                    }
                                                }
                                            }
                                        }
                                        Node {
                                            id: mixamorig_RightHandRing1
                                            objectName: "mixamorig:RightHandRing1"
                                            position: Qt.vector3d(-9.1036, -0.0439005, -1.86507)
                                            rotation: Qt.quaternion(1, -1.8898e-08, 0, 0)
                                            Node {
                                                id: mixamorig_RightHandRing2
                                                objectName: "mixamorig:RightHandRing2"
                                                position: Qt.vector3d(-3.15403, 4.51062e-05, 4.86271e-05)
                                                rotation: Qt.quaternion(1, 1.31145e-08, 0, 0)
                                                Node {
                                                    id: mixamorig_RightHandRing3
                                                    objectName: "mixamorig:RightHandRing3"
                                                    position: Qt.vector3d(-2.93768, -4.66273e-05, -4.04967e-05)
                                                    rotation: Qt.quaternion(1, 8.8976e-09, 0, 0)
                                                    Node {
                                                        id: mixamorig_RightHandRing4
                                                        objectName: "mixamorig:RightHandRing4"
                                                        position: Qt.vector3d(-2.64745, 2.9544e-05, -3.00017e-06)
                                                        rotation: Qt.quaternion(1, -3.76588e-13, 0, 0)
                                                    }
                                                }
                                            }
                                        }
                                        Node {
                                            id: mixamorig_RightHandMiddle1
                                            objectName: "mixamorig:RightHandMiddle1"
                                            position: Qt.vector3d(-9.53252, -6.78797e-07, 1.50535e-05)
                                            rotation: Qt.quaternion(1, -2.24741e-08, 0, 0)
                                            Node {
                                                id: mixamorig_RightHandMiddle2
                                                objectName: "mixamorig:RightHandMiddle2"
                                                position: Qt.vector3d(-3.69823, 1.48059e-05, -2.18761e-05)
                                                rotation: Qt.quaternion(1, 1.6326e-08, 0, 0)
                                                Node {
                                                    id: mixamorig_RightHandMiddle3
                                                    objectName: "mixamorig:RightHandMiddle3"
                                                    position: Qt.vector3d(-2.95092, -6.16991e-07, 1.32142e-07)
                                                    rotation: Qt.quaternion(1, 3.33632e-09, 0, 0)
                                                    Node {
                                                        id: mixamorig_RightHandMiddle4
                                                        objectName: "mixamorig:RightHandMiddle4"
                                                        position: Qt.vector3d(-2.8339, 1.46083e-05, 5.4009e-05)
                                                    }
                                                }
                                            }
                                        }
                                        Node {
                                            id: mixamorig_RightHandIndex1
                                            objectName: "mixamorig:RightHandIndex1"
                                            position: Qt.vector3d(-9.10829, -0.51677, 2.26012)
                                            rotation: Qt.quaternion(1, 7.10543e-15, 0, 0)
                                            Node {
                                                id: mixamorig_RightHandIndex2
                                                objectName: "mixamorig:RightHandIndex2"
                                                position: Qt.vector3d(-3.67641, 3.0144e-05, 3.18327e-05)
                                                rotation: Qt.quaternion(1, -4.24672e-09, 0, 0)
                                                Node {
                                                    id: mixamorig_RightHandIndex3
                                                    objectName: "mixamorig:RightHandIndex3"
                                                    position: Qt.vector3d(-2.88307, -3.08677e-05, 4.06789e-05)
                                                    rotation: Qt.quaternion(1, 1.69476e-08, 0, 0)
                                                    Node {
                                                        id: mixamorig_RightHandIndex4
                                                        objectName: "mixamorig:RightHandIndex4"
                                                        position: Qt.vector3d(-2.39273, 4.53325e-05, 2.79552e-05)
                                                        rotation: Qt.quaternion(1, 3.83693e-13, 0, 0)
                                                    }
                                                }
                                            }
                                        }
                                        Node {
                                            id: mixamorig_RightHandThumb1
                                            objectName: "mixamorig:RightHandThumb1"
                                            position: Qt.vector3d(-2.46481, -1.57269, 2.68263)
                                            rotation: Qt.quaternion(1, 7.10543e-15, 0, 0)
                                            Node {
                                                id: mixamorig_RightHandThumb2
                                                objectName: "mixamorig:RightHandThumb2"
                                                position: Qt.vector3d(-3.22978, -1.8647, 1.86472)
                                                rotation: Qt.quaternion(1, 7.10543e-15, 0, 0)
                                                Node {
                                                    id: mixamorig_RightHandThumb3
                                                    objectName: "mixamorig:RightHandThumb3"
                                                    position: Qt.vector3d(-2.65261, -1.53143, 1.53145)
                                                    rotation: Qt.quaternion(1, -2.36211e-08, 0, 0)
                                                    Node {
                                                        id: mixamorig_RightHandThumb4
                                                        objectName: "mixamorig:RightHandThumb4"
                                                        position: Qt.vector3d(-1.95459, -1.12845, 1.12851)
                                                        rotation: Qt.quaternion(1, 2.36211e-08, 0, 0)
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
                position: Qt.vector3d(8.20778, -6.75171, -1.59956)
                rotation: Qt.quaternion(1, 2.68663e-09, 0, 0)
                Node {
                    id: mixamorig_LeftLeg
                    objectName: "mixamorig:LeftLeg"
                    position: Qt.vector3d(-9.53674e-07, -44.3705, 0.284643)
                    rotation: Qt.quaternion(1, -1.00395e-09, 0, 0)
                    Node {
                        id: mixamorig_LeftFoot
                        objectName: "mixamorig:LeftFoot"
                        position: Qt.vector3d(9.53674e-07, -44.4279, -2.98219)
                        Node {
                            id: mixamorig_LeftToeBase
                            objectName: "mixamorig:LeftToeBase"
                            position: Qt.vector3d(-2.86102e-06, -8.72867, 10.7106)
                            Node {
                                id: mixamorig_LeftToe_End
                                objectName: "mixamorig:LeftToe_End"
                                position: Qt.vector3d(-2.86102e-06, -0.000679014, 9.27814)
                            }
                        }
                    }
                }
            }
            Node {
                id: mixamorig_RightUpLeg
                objectName: "mixamorig:RightUpLeg"
                position: Qt.vector3d(-8.2078, -6.75166, -1.59956)
                rotation: Qt.quaternion(1, 2.68663e-09, 0, 0)
                Node {
                    id: mixamorig_RightLeg
                    objectName: "mixamorig:RightLeg"
                    position: Qt.vector3d(-9.53674e-07, -44.3705, 0.286157)
                    rotation: Qt.quaternion(1, -1.00394e-09, 0, 0)
                    Node {
                        id: mixamorig_RightFoot
                        objectName: "mixamorig:RightFoot"
                        position: Qt.vector3d(0, -44.4277, -2.98379)
                        rotation: Qt.quaternion(1, 3.55271e-15, 0, 0)
                        Node {
                            id: mixamorig_RightToeBase
                            objectName: "mixamorig:RightToeBase"
                            position: Qt.vector3d(-1.90735e-06, -8.72867, 10.7106)
                            Node {
                                id: mixamorig_RightToe_End
                                objectName: "mixamorig:RightToe_End"
                                position: Qt.vector3d(-1.90735e-06, -0.00067806, 9.27812)
                            }
                        }
                    }
                }
            }
        }
    }

    // Animations:
    Timeline {
        id: agree_timeline
        objectName: "agree"
        property real framesPerSecond: 1000
        startFrame: 0
        endFrame: 1834
        currentFrame: 0
        enabled: true
        animations: TimelineAnimation {
            duration: 1834
            from: 0
            to: 1834
            running: true
            loops: Animation.Infinite
        }
        KeyframeGroup {
            target: mixamorig_RightEye
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightEye_rotation_0.qad"
        }
        KeyframeGroup {
            target: mixamorig_Hips
            property: "position"
            keyframeSource: "animations/mixamorig_Hips_position_0.qad"
        }
        KeyframeGroup {
            target: mixamorig_Hips
            property: "rotation"
            keyframeSource: "animations/mixamorig_Hips_rotation_0.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine
            property: "position"
            keyframeSource: "animations/mixamorig_Spine_position_0.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine_rotation_0.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine1
            property: "position"
            keyframeSource: "animations/mixamorig_Spine1_position_0.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine1
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine1_rotation_0.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine2
            property: "position"
            keyframeSource: "animations/mixamorig_Spine2_position_0.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine2
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine2_rotation_0.qad"
        }
        KeyframeGroup {
            target: mixamorig_Neck
            property: "position"
            keyframeSource: "animations/mixamorig_Neck_position_0.qad"
        }
        KeyframeGroup {
            target: mixamorig_Neck
            property: "rotation"
            keyframeSource: "animations/mixamorig_Neck_rotation_0.qad"
        }
        KeyframeGroup {
            target: mixamorig_Head
            property: "position"
            keyframeSource: "animations/mixamorig_Head_position_0.qad"
        }
        KeyframeGroup {
            target: mixamorig_Head
            property: "rotation"
            keyframeSource: "animations/mixamorig_Head_rotation_0.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightLeg
            property: "position"
            keyframeSource: "animations/mixamorig_RightLeg_position_0.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightLeg_rotation_0.qad"
        }
        KeyframeGroup {
            target: mixamorig_HeadTop_End
            property: "position"
            keyframeSource: "animations/mixamorig_HeadTop_End_position_0.qad"
        }
        KeyframeGroup {
            target: mixamorig_HeadTop_End
            property: "rotation"
            keyframeSource: "animations/mixamorig_HeadTop_End_rotation_0.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightUpLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightUpLeg_rotation_0.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftEye
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftEye_rotation_0.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftShoulder
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftShoulder_rotation_0.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftArm
            property: "position"
            keyframeSource: "animations/mixamorig_LeftArm_position_0.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftArm_rotation_0.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftForeArm
            property: "position"
            keyframeSource: "animations/mixamorig_LeftForeArm_position_0.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftForeArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftForeArm_rotation_0.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHand
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHand_position_0.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHand
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHand_rotation_0.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb1_rotation_0.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb2_rotation_0.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb3_rotation_0.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb4
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandThumb4_position_0.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb4_rotation_0.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex1
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandIndex1_position_0.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex1_rotation_0.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex2
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandIndex2_position_0.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex2_rotation_0.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex3
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandIndex3_position_0.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex3_rotation_0.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex4
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandIndex4_position_0.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex4_rotation_0.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle1
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandMiddle1_position_0.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle1_rotation_0.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle2
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandMiddle2_position_0.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle2_rotation_0.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle3
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandMiddle3_position_0.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle3_rotation_0.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle4
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandMiddle4_position_0.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle4_rotation_0.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing1
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandRing1_position_0.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing1_rotation_0.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing2
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandRing2_position_0.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing2_rotation_0.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing3
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandRing3_position_0.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing3_rotation_0.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing4
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandRing4_position_0.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing4_rotation_0.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky1
            property: "position"
            Keyframe {
                frame: 0
                value: Qt.vector3d(8.07778, -0.488654, -3.80607)
            }
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky1_rotation_0.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky2
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandPinky2_position_0.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky2_rotation_0.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky3
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandPinky3_position_0.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky3_rotation_0.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky4
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandPinky4_position_0.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky4_rotation_0.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightShoulder
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightShoulder_rotation_0.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightArm
            property: "position"
            keyframeSource: "animations/mixamorig_RightArm_position_0.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightArm_rotation_0.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightForeArm
            property: "position"
            keyframeSource: "animations/mixamorig_RightForeArm_position_0.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightForeArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightForeArm_rotation_0.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHand
            property: "position"
            keyframeSource: "animations/mixamorig_RightHand_position_0.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHand
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHand_rotation_0.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky1
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandPinky1_position_0.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky1_rotation_0.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky2
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandPinky2_position_0.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky2_rotation_0.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky3
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandPinky3_position_0.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky3_rotation_0.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky4
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandPinky4_position_0.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky4_rotation_0.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing1
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandRing1_position_0.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing1_rotation_0.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing2
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandRing2_position_0.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing2_rotation_0.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing3
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandRing3_position_0.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing3_rotation_0.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing4
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandRing4_position_0.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing4_rotation_0.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle1
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandMiddle1_position_0.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle1_rotation_0.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle2
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandMiddle2_position_0.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle2_rotation_0.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle3
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandMiddle3_position_0.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle3_rotation_0.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle4
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandMiddle4_position_0.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle4_rotation_0.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex1
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandIndex1_position_0.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex1_rotation_0.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex2
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandIndex2_position_0.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex2_rotation_0.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex3
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandIndex3_position_0.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex3_rotation_0.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex4
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandIndex4_position_0.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex4_rotation_0.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb1_rotation_0.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb2_rotation_0.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb3_rotation_0.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb4
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandThumb4_position_0.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb4_rotation_0.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftUpLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftUpLeg_rotation_0.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftLeg
            property: "position"
            keyframeSource: "animations/mixamorig_LeftLeg_position_0.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftLeg_rotation_0.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftFoot
            property: "position"
            keyframeSource: "animations/mixamorig_LeftFoot_position_0.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftFoot
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftFoot_rotation_0.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftToeBase
            property: "position"
            keyframeSource: "animations/mixamorig_LeftToeBase_position_0.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftToeBase
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftToeBase_rotation_0.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftToe_End
            property: "position"
            keyframeSource: "animations/mixamorig_LeftToe_End_position_0.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftToe_End
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftToe_End_rotation_0.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightFoot
            property: "position"
            keyframeSource: "animations/mixamorig_RightFoot_position_0.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightFoot
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightFoot_rotation_0.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightToeBase
            property: "position"
            keyframeSource: "animations/mixamorig_RightToeBase_position_0.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightToeBase
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightToeBase_rotation_0.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightToe_End
            property: "position"
            keyframeSource: "animations/mixamorig_RightToe_End_position_0.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightToe_End
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightToe_End_rotation_0.qad"
        }
    }
    Timeline {
        id: headShake_timeline
        objectName: "headShake"
        property real framesPerSecond: 1000
        startFrame: 0
        endFrame: 2567
        currentFrame: 0
        enabled: true
        animations: TimelineAnimation {
            duration: 2567
            from: 0
            to: 2567
            running: true
            loops: Animation.Infinite
        }
        KeyframeGroup {
            target: mixamorig_RightEye
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightEye_rotation_1.qad"
        }
        KeyframeGroup {
            target: mixamorig_Hips
            property: "position"
            keyframeSource: "animations/mixamorig_Hips_position_1.qad"
        }
        KeyframeGroup {
            target: mixamorig_Hips
            property: "rotation"
            keyframeSource: "animations/mixamorig_Hips_rotation_1.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine
            property: "position"
            keyframeSource: "animations/mixamorig_Spine_position_1.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine_rotation_1.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine1
            property: "position"
            keyframeSource: "animations/mixamorig_Spine1_position_1.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine1
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine1_rotation_1.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine2
            property: "position"
            keyframeSource: "animations/mixamorig_Spine2_position_1.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine2
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine2_rotation_1.qad"
        }
        KeyframeGroup {
            target: mixamorig_Neck
            property: "position"
            keyframeSource: "animations/mixamorig_Neck_position_1.qad"
        }
        KeyframeGroup {
            target: mixamorig_Neck
            property: "rotation"
            keyframeSource: "animations/mixamorig_Neck_rotation_1.qad"
        }
        KeyframeGroup {
            target: mixamorig_Head
            property: "position"
            keyframeSource: "animations/mixamorig_Head_position_1.qad"
        }
        KeyframeGroup {
            target: mixamorig_Head
            property: "rotation"
            keyframeSource: "animations/mixamorig_Head_rotation_1.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightLeg
            property: "position"
            keyframeSource: "animations/mixamorig_RightLeg_position_1.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightLeg_rotation_1.qad"
        }
        KeyframeGroup {
            target: mixamorig_HeadTop_End
            property: "position"
            keyframeSource: "animations/mixamorig_HeadTop_End_position_1.qad"
        }
        KeyframeGroup {
            target: mixamorig_HeadTop_End
            property: "rotation"
            keyframeSource: "animations/mixamorig_HeadTop_End_rotation_1.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightUpLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightUpLeg_rotation_1.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftEye
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftEye_rotation_1.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftShoulder
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftShoulder_rotation_1.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftArm
            property: "position"
            keyframeSource: "animations/mixamorig_LeftArm_position_1.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftArm_rotation_1.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftForeArm
            property: "position"
            keyframeSource: "animations/mixamorig_LeftForeArm_position_1.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftForeArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftForeArm_rotation_1.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHand
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHand_position_1.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHand
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHand_rotation_1.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb1_rotation_1.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb2_rotation_1.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb3_rotation_1.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb4
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandThumb4_position_1.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb4_rotation_1.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex1
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandIndex1_position_1.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex1_rotation_1.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex2
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandIndex2_position_1.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex2_rotation_1.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex3
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandIndex3_position_1.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex3_rotation_1.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex4
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandIndex4_position_1.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex4_rotation_1.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle1
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandMiddle1_position_1.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle1_rotation_1.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle2
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandMiddle2_position_1.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle2_rotation_1.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle3
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandMiddle3_position_1.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle3_rotation_1.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle4
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandMiddle4_position_1.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle4_rotation_1.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing1
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandRing1_position_1.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing1_rotation_1.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing2
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandRing2_position_1.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing2_rotation_1.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing3
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandRing3_position_1.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing3_rotation_1.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing4
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandRing4_position_1.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing4_rotation_1.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky1
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandPinky1_position_1.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky1_rotation_1.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky2
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandPinky2_position_1.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky2_rotation_1.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky3
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandPinky3_position_1.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky3_rotation_1.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky4
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandPinky4_position_1.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky4_rotation_1.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightShoulder
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightShoulder_rotation_1.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightArm
            property: "position"
            keyframeSource: "animations/mixamorig_RightArm_position_1.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightArm_rotation_1.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightForeArm
            property: "position"
            keyframeSource: "animations/mixamorig_RightForeArm_position_1.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightForeArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightForeArm_rotation_1.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHand
            property: "position"
            keyframeSource: "animations/mixamorig_RightHand_position_1.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHand
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHand_rotation_1.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky1
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandPinky1_position_1.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky1
            property: "rotation"
            Keyframe {
                frame: 0
                value: Qt.quaternion(0.97259, -0.0033996, -0.042888, 0.228514)
            }
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky2
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandPinky2_position_1.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky2_rotation_1.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky3
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandPinky3_position_1.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky3_rotation_1.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky4
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandPinky4_position_1.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky4_rotation_1.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing1
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandRing1_position_1.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing1
            property: "rotation"
            Keyframe {
                frame: 0
                value: Qt.quaternion(0.983763, -0.00450166, -0.0263764, 0.177464)
            }
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing2
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandRing2_position_1.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing2_rotation_1.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing3
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandRing3_position_1.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing3_rotation_1.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing4
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandRing4_position_1.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing4_rotation_1.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle1
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandMiddle1_position_1.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle1
            property: "rotation"
            Keyframe {
                frame: 0
                value: Qt.quaternion(0.991259, -0.00368984, -0.0188615, 0.130524)
            }
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle2
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandMiddle2_position_1.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle2_rotation_1.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle3
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandMiddle3_position_1.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle3_rotation_1.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle4
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandMiddle4_position_1.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle4_rotation_1.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex1
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandIndex1_position_1.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex1_rotation_1.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex2
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandIndex2_position_1.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex2_rotation_1.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex3
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandIndex3_position_1.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex3_rotation_1.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex4
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandIndex4_position_1.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex4_rotation_1.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb1
            property: "rotation"
            Keyframe {
                frame: 0
                value: Qt.quaternion(0.999213, -0.0145555, -0.00198821, -0.0368619)
            }
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb2
            property: "rotation"
            Keyframe {
                frame: 0
                value: Qt.quaternion(0.946886, 0.141859, -0.238245, -0.162854)
            }
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb3
            property: "rotation"
            Keyframe {
                frame: 0
                value: Qt.quaternion(0.98471, -0.130953, -0.0456055, -0.105438)
            }
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb4
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandThumb4_position_1.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb4_rotation_1.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftUpLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftUpLeg_rotation_1.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftLeg
            property: "position"
            keyframeSource: "animations/mixamorig_LeftLeg_position_1.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftLeg_rotation_1.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftFoot
            property: "position"
            keyframeSource: "animations/mixamorig_LeftFoot_position_1.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftFoot
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftFoot_rotation_1.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftToeBase
            property: "position"
            keyframeSource: "animations/mixamorig_LeftToeBase_position_1.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftToeBase
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftToeBase_rotation_1.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftToe_End
            property: "position"
            keyframeSource: "animations/mixamorig_LeftToe_End_position_1.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftToe_End
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftToe_End_rotation_1.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightFoot
            property: "position"
            keyframeSource: "animations/mixamorig_RightFoot_position_1.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightFoot
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightFoot_rotation_1.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightToeBase
            property: "position"
            keyframeSource: "animations/mixamorig_RightToeBase_position_1.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightToeBase
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightToeBase_rotation_1.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightToe_End
            property: "position"
            keyframeSource: "animations/mixamorig_RightToe_End_position_1.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightToe_End
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightToe_End_rotation_1.qad"
        }
    }
    Timeline {
        id: idle_timeline
        objectName: "idle"
        property real framesPerSecond: 1000
        startFrame: 0
        endFrame: 2500
        currentFrame: 0
        enabled: true
        animations: TimelineAnimation {
            duration: 2500
            from: 0
            to: 2500
            running: true
            loops: Animation.Infinite
        }
        KeyframeGroup {
            target: mixamorig_RightEye
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightEye_rotation_2.qad"
        }
        KeyframeGroup {
            target: mixamorig_Hips
            property: "position"
            keyframeSource: "animations/mixamorig_Hips_position_2.qad"
        }
        KeyframeGroup {
            target: mixamorig_Hips
            property: "rotation"
            keyframeSource: "animations/mixamorig_Hips_rotation_2.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine
            property: "position"
            keyframeSource: "animations/mixamorig_Spine_position_2.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine_rotation_2.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine1
            property: "position"
            keyframeSource: "animations/mixamorig_Spine1_position_2.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine1
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine1_rotation_2.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine2
            property: "position"
            keyframeSource: "animations/mixamorig_Spine2_position_2.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine2
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine2_rotation_2.qad"
        }
        KeyframeGroup {
            target: mixamorig_Neck
            property: "position"
            keyframeSource: "animations/mixamorig_Neck_position_2.qad"
        }
        KeyframeGroup {
            target: mixamorig_Neck
            property: "rotation"
            keyframeSource: "animations/mixamorig_Neck_rotation_2.qad"
        }
        KeyframeGroup {
            target: mixamorig_Head
            property: "position"
            keyframeSource: "animations/mixamorig_Head_position_2.qad"
        }
        KeyframeGroup {
            target: mixamorig_Head
            property: "rotation"
            keyframeSource: "animations/mixamorig_Head_rotation_2.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightLeg
            property: "position"
            keyframeSource: "animations/mixamorig_RightLeg_position_2.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightLeg_rotation_2.qad"
        }
        KeyframeGroup {
            target: mixamorig_HeadTop_End
            property: "position"
            keyframeSource: "animations/mixamorig_HeadTop_End_position_2.qad"
        }
        KeyframeGroup {
            target: mixamorig_HeadTop_End
            property: "rotation"
            keyframeSource: "animations/mixamorig_HeadTop_End_rotation_2.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightUpLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightUpLeg_rotation_2.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftEye
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftEye_rotation_2.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftShoulder
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftShoulder_rotation_2.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftArm
            property: "position"
            keyframeSource: "animations/mixamorig_LeftArm_position_2.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftArm_rotation_2.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftForeArm
            property: "position"
            keyframeSource: "animations/mixamorig_LeftForeArm_position_2.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftForeArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftForeArm_rotation_2.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHand
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHand_position_2.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHand
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHand_rotation_2.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb1_rotation_2.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb2_rotation_2.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb3_rotation_2.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb4
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandThumb4_position_2.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb4_rotation_2.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex1
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandIndex1_position_2.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex1_rotation_2.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex2
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandIndex2_position_2.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex2_rotation_2.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex3
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandIndex3_position_2.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex3_rotation_2.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex4
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandIndex4_position_2.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex4_rotation_2.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle1
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandMiddle1_position_2.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle1_rotation_2.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle2
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandMiddle2_position_2.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle2_rotation_2.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle3
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandMiddle3_position_2.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle3_rotation_2.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle4
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandMiddle4_position_2.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle4_rotation_2.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing1
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandRing1_position_2.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing1_rotation_2.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing2
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandRing2_position_2.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing2_rotation_2.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing3
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandRing3_position_2.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing3_rotation_2.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing4
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandRing4_position_2.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing4_rotation_2.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky1
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandPinky1_position_2.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky1_rotation_2.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky2
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandPinky2_position_2.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky2_rotation_2.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky3
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandPinky3_position_2.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky3_rotation_2.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky4
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandPinky4_position_2.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky4_rotation_2.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightShoulder
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightShoulder_rotation_2.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightArm
            property: "position"
            keyframeSource: "animations/mixamorig_RightArm_position_2.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightArm_rotation_2.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightForeArm
            property: "position"
            keyframeSource: "animations/mixamorig_RightForeArm_position_2.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightForeArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightForeArm_rotation_2.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHand
            property: "position"
            keyframeSource: "animations/mixamorig_RightHand_position_2.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHand
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHand_rotation_2.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky1
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandPinky1_position_2.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky1_rotation_2.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky2
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandPinky2_position_2.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky2_rotation_2.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky3
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandPinky3_position_2.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky3_rotation_2.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky4
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandPinky4_position_2.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky4_rotation_2.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing1
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandRing1_position_2.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing1_rotation_2.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing2
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandRing2_position_2.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing2_rotation_2.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing3
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandRing3_position_2.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing3_rotation_2.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing4
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandRing4_position_2.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing4_rotation_2.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle1
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandMiddle1_position_2.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle1_rotation_2.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle2
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandMiddle2_position_2.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle2_rotation_2.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle3
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandMiddle3_position_2.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle3_rotation_2.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle4
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandMiddle4_position_2.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle4_rotation_2.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex1
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandIndex1_position_2.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex1_rotation_2.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex2
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandIndex2_position_2.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex2_rotation_2.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex3
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandIndex3_position_2.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex3_rotation_2.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex4
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandIndex4_position_2.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex4_rotation_2.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb1
            property: "rotation"
            Keyframe {
                frame: 0
                value: Qt.quaternion(0.987496, -0.112172, -0.10525, -0.0345293)
            }
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb2_rotation_2.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb3_rotation_2.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb4
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandThumb4_position_2.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb4_rotation_2.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftUpLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftUpLeg_rotation_2.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftLeg
            property: "position"
            keyframeSource: "animations/mixamorig_LeftLeg_position_2.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftLeg_rotation_2.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftFoot
            property: "position"
            keyframeSource: "animations/mixamorig_LeftFoot_position_2.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftFoot
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftFoot_rotation_2.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftToeBase
            property: "position"
            keyframeSource: "animations/mixamorig_LeftToeBase_position_2.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftToeBase
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftToeBase_rotation_2.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftToe_End
            property: "position"
            keyframeSource: "animations/mixamorig_LeftToe_End_position_2.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftToe_End
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftToe_End_rotation_2.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightFoot
            property: "position"
            keyframeSource: "animations/mixamorig_RightFoot_position_2.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightFoot
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightFoot_rotation_2.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightToeBase
            property: "position"
            keyframeSource: "animations/mixamorig_RightToeBase_position_2.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightToeBase
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightToeBase_rotation_2.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightToe_End
            property: "position"
            keyframeSource: "animations/mixamorig_RightToe_End_position_2.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightToe_End
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightToe_End_rotation_2.qad"
        }
    }
    Timeline {
        id: run_timeline
        objectName: "run"
        property real framesPerSecond: 1000
        startFrame: 0
        endFrame: 700
        currentFrame: 0
        enabled: true
        animations: TimelineAnimation {
            duration: 700
            from: 0
            to: 700
            running: true
            loops: Animation.Infinite
        }
        KeyframeGroup {
            target: mixamorig_RightEye
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightEye_rotation_3.qad"
        }
        KeyframeGroup {
            target: mixamorig_Hips
            property: "position"
            keyframeSource: "animations/mixamorig_Hips_position_3.qad"
        }
        KeyframeGroup {
            target: mixamorig_Hips
            property: "rotation"
            keyframeSource: "animations/mixamorig_Hips_rotation_3.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine
            property: "position"
            keyframeSource: "animations/mixamorig_Spine_position_3.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine_rotation_3.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine1
            property: "position"
            keyframeSource: "animations/mixamorig_Spine1_position_3.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine1
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine1_rotation_3.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine2
            property: "position"
            keyframeSource: "animations/mixamorig_Spine2_position_3.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine2
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine2_rotation_3.qad"
        }
        KeyframeGroup {
            target: mixamorig_Neck
            property: "position"
            keyframeSource: "animations/mixamorig_Neck_position_3.qad"
        }
        KeyframeGroup {
            target: mixamorig_Neck
            property: "rotation"
            keyframeSource: "animations/mixamorig_Neck_rotation_3.qad"
        }
        KeyframeGroup {
            target: mixamorig_Head
            property: "position"
            keyframeSource: "animations/mixamorig_Head_position_3.qad"
        }
        KeyframeGroup {
            target: mixamorig_Head
            property: "rotation"
            keyframeSource: "animations/mixamorig_Head_rotation_3.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightLeg
            property: "position"
            keyframeSource: "animations/mixamorig_RightLeg_position_3.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightLeg_rotation_3.qad"
        }
        KeyframeGroup {
            target: mixamorig_HeadTop_End
            property: "position"
            keyframeSource: "animations/mixamorig_HeadTop_End_position_3.qad"
        }
        KeyframeGroup {
            target: mixamorig_HeadTop_End
            property: "rotation"
            keyframeSource: "animations/mixamorig_HeadTop_End_rotation_3.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightUpLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightUpLeg_rotation_3.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftEye
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftEye_rotation_3.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftShoulder
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftShoulder_rotation_3.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftArm
            property: "position"
            keyframeSource: "animations/mixamorig_LeftArm_position_3.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftArm_rotation_3.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftForeArm
            property: "position"
            keyframeSource: "animations/mixamorig_LeftForeArm_position_3.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftForeArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftForeArm_rotation_3.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHand
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHand_position_3.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHand
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHand_rotation_3.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb1_rotation_3.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb2_rotation_3.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb3_rotation_3.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb4_rotation_3.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex1
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandIndex1_position_3.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex1_rotation_3.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex2
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandIndex2_position_3.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex2_rotation_3.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex3
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandIndex3_position_3.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex3_rotation_3.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex4
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandIndex4_position_3.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex4_rotation_3.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle1
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandMiddle1_position_3.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle1_rotation_3.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle2
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandMiddle2_position_3.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle2_rotation_3.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle3
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandMiddle3_position_3.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle3_rotation_3.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle4
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandMiddle4_position_3.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle4_rotation_3.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing1
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandRing1_position_3.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing1_rotation_3.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing2
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandRing2_position_3.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing2_rotation_3.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing3
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandRing3_position_3.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing3_rotation_3.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing4
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandRing4_position_3.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing4_rotation_3.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky1
            property: "position"
            Keyframe {
                frame: 0
                value: Qt.vector3d(8.0778, -0.488656, -3.80607)
            }
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky1_rotation_3.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky2
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandPinky2_position_3.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky2_rotation_3.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky3
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandPinky3_position_3.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky3_rotation_3.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky4
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandPinky4_position_3.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky4_rotation_3.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightShoulder
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightShoulder_rotation_3.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightArm
            property: "position"
            keyframeSource: "animations/mixamorig_RightArm_position_3.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightArm_rotation_3.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightForeArm
            property: "position"
            keyframeSource: "animations/mixamorig_RightForeArm_position_3.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightForeArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightForeArm_rotation_3.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHand
            property: "position"
            keyframeSource: "animations/mixamorig_RightHand_position_3.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHand
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHand_rotation_3.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky1
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandPinky1_position_3.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky1_rotation_3.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky2
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandPinky2_position_3.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky2_rotation_3.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky3
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandPinky3_position_3.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky3_rotation_3.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky4
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandPinky4_position_3.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky4_rotation_3.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing1
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandRing1_position_3.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing1_rotation_3.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing2
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandRing2_position_3.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing2_rotation_3.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing3
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandRing3_position_3.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing3_rotation_3.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing4
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandRing4_position_3.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing4_rotation_3.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle1
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandMiddle1_position_3.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle1_rotation_3.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle2
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandMiddle2_position_3.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle2_rotation_3.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle3
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandMiddle3_position_3.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle3_rotation_3.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle4
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandMiddle4_position_3.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle4_rotation_3.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex1
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandIndex1_position_3.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex1_rotation_3.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex2
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandIndex2_position_3.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex2_rotation_3.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex3
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandIndex3_position_3.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex3_rotation_3.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex4
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandIndex4_position_3.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex4_rotation_3.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb1_rotation_3.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb2
            property: "rotation"
            Keyframe {
                frame: 0
                value: Qt.quaternion(0.979219, 0.0301752, -0.198057, -0.0315175)
            }
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb3
            property: "rotation"
            Keyframe {
                frame: 0
                value: Qt.quaternion(0.98935, -0.112001, 0.0826211, 0.0426215)
            }
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb4_rotation_3.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftUpLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftUpLeg_rotation_3.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftLeg
            property: "position"
            keyframeSource: "animations/mixamorig_LeftLeg_position_3.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftLeg_rotation_3.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftFoot
            property: "position"
            keyframeSource: "animations/mixamorig_LeftFoot_position_3.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftFoot
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftFoot_rotation_3.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftToeBase
            property: "position"
            keyframeSource: "animations/mixamorig_LeftToeBase_position_3.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftToeBase
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftToeBase_rotation_3.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftToe_End
            property: "position"
            keyframeSource: "animations/mixamorig_LeftToe_End_position_3.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftToe_End
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftToe_End_rotation_3.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightFoot
            property: "position"
            keyframeSource: "animations/mixamorig_RightFoot_position_3.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightFoot
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightFoot_rotation_3.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightToeBase
            property: "position"
            keyframeSource: "animations/mixamorig_RightToeBase_position_3.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightToeBase
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightToeBase_rotation_3.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightToe_End
            property: "position"
            keyframeSource: "animations/mixamorig_RightToe_End_position_3.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightToe_End
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightToe_End_rotation_3.qad"
        }
    }
    Timeline {
        id: sad_pose_timeline
        objectName: "sad_pose"
        property real framesPerSecond: 1000
        startFrame: 0
        endFrame: 67
        currentFrame: 0
        enabled: true
        animations: TimelineAnimation {
            duration: 67
            from: 0
            to: 67
            running: true
            loops: Animation.Infinite
        }
        KeyframeGroup {
            target: mixamorig_RightEye
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightEye_rotation_4.qad"
        }
        KeyframeGroup {
            target: mixamorig_Hips
            property: "position"
            Keyframe {
                frame: 33.3333
                value: Qt.vector3d(-0.0929871, 102.839, 1.80438)
            }
        }
        KeyframeGroup {
            target: mixamorig_Hips
            property: "rotation"
            Keyframe {
                frame: 33.3333
                value: Qt.quaternion(0.998923, 0.033326, -0.0321762, -0.00246927)
            }
        }
        KeyframeGroup {
            target: mixamorig_Spine
            property: "position"
            keyframeSource: "animations/mixamorig_Spine_position_4.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine_rotation_4.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine1
            property: "position"
            keyframeSource: "animations/mixamorig_Spine1_position_4.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine1
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine1_rotation_4.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine2
            property: "position"
            keyframeSource: "animations/mixamorig_Spine2_position_4.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine2
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine2_rotation_4.qad"
        }
        KeyframeGroup {
            target: mixamorig_Neck
            property: "position"
            Keyframe {
                frame: 33.3333
                value: Qt.vector3d(8.7188e-07, 16.6717, -2.51617)
            }
        }
        KeyframeGroup {
            target: mixamorig_Neck
            property: "rotation"
            keyframeSource: "animations/mixamorig_Neck_rotation_4.qad"
        }
        KeyframeGroup {
            target: mixamorig_Head
            property: "position"
            keyframeSource: "animations/mixamorig_Head_position_4.qad"
        }
        KeyframeGroup {
            target: mixamorig_Head
            property: "rotation"
            keyframeSource: "animations/mixamorig_Head_rotation_4.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightLeg
            property: "rotation"
            Keyframe {
                frame: 33.3333
                value: Qt.quaternion(0.998602, 0.044884, 0.0136468, -0.024369)
            }
        }
        KeyframeGroup {
            target: mixamorig_HeadTop_End
            property: "position"
            keyframeSource: "animations/mixamorig_HeadTop_End_position_4.qad"
        }
        KeyframeGroup {
            target: mixamorig_HeadTop_End
            property: "rotation"
            keyframeSource: "animations/mixamorig_HeadTop_End_rotation_4.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightUpLeg
            property: "rotation"
            Keyframe {
                frame: 33.3333
                value: Qt.quaternion(0.991921, -0.0758592, -0.08089, -0.0616031)
            }
        }
        KeyframeGroup {
            target: mixamorig_LeftEye
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftEye_rotation_4.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftShoulder
            property: "rotation"
            Keyframe {
                frame: 33.3333
                value: Qt.quaternion(0.991398, 0.02216, -0.0976845, -0.0842382)
            }
        }
        KeyframeGroup {
            target: mixamorig_LeftArm
            property: "position"
            keyframeSource: "animations/mixamorig_LeftArm_position_4.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftArm_rotation_4.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftForeArm
            property: "position"
            keyframeSource: "animations/mixamorig_LeftForeArm_position_4.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftForeArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftForeArm_rotation_4.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHand
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHand_position_4.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHand
            property: "rotation"
            Keyframe {
                frame: 33.3333
                value: Qt.quaternion(0.997006, 0.0162035, -0.0157901, -0.073939)
            }
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb1
            property: "rotation"
            Keyframe {
                frame: 33.3333
                value: Qt.quaternion(0.984619, -0.00283487, -0.0528102, 0.166519)
            }
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb2
            property: "rotation"
            Keyframe {
                frame: 33.3333
                value: Qt.quaternion(0.960201, 0.159284, 0.227559, 0.0293136)
            }
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb3
            property: "rotation"
            Keyframe {
                frame: 33.3333
                value: Qt.quaternion(0.998967, 0.0282314, -0.00953635, 0.0343204)
            }
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb4_rotation_4.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex1
            property: "position"
            Keyframe {
                frame: 33.3333
                value: Qt.vector3d(9.1093, -0.517069, 2.26007)
            }
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex1
            property: "rotation"
            Keyframe {
                frame: 33.3333
                value: Qt.quaternion(0.978029, -0.00410604, 0.0390825, -0.204733)
            }
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex2
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandIndex2_position_4.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex2_rotation_4.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex3
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandIndex3_position_4.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex3_rotation_4.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex4
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandIndex4_position_4.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex4_rotation_4.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle1
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandMiddle1_position_4.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle1
            property: "rotation"
            Keyframe {
                frame: 33.3333
                value: Qt.quaternion(0.9728, 0.00435814, 0.0789072, -0.217748)
            }
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle2
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandMiddle2_position_4.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle2_rotation_4.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle3
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandMiddle3_position_4.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle3_rotation_4.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle4
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandMiddle4_position_4.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle4_rotation_4.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing1
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandRing1_position_4.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing1
            property: "rotation"
            Keyframe {
                frame: 33.3333
                value: Qt.quaternion(0.951502, 0.00339469, 0.0786445, -0.297403)
            }
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing2
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandRing2_position_4.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing2_rotation_4.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing3
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandRing3_position_4.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing3_rotation_4.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing4
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandRing4_position_4.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing4_rotation_4.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky1
            property: "position"
            Keyframe {
                frame: 33.3333
                value: Qt.vector3d(8.07779, -0.488654, -3.80607)
            }
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky1
            property: "rotation"
            Keyframe {
                frame: 33.3333
                value: Qt.quaternion(0.917116, -0.0142231, 0.11434, -0.381606)
            }
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky2
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandPinky2_position_4.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky2_rotation_4.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky3
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandPinky3_position_4.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky3_rotation_4.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky4
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandPinky4_position_4.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky4_rotation_4.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightShoulder
            property: "rotation"
            Keyframe {
                frame: 33.3333
                value: Qt.quaternion(0.986806, 0.0302176, 0.126991, 0.0957796)
            }
        }
        KeyframeGroup {
            target: mixamorig_RightArm
            property: "position"
            keyframeSource: "animations/mixamorig_RightArm_position_4.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightArm_rotation_4.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightForeArm
            property: "position"
            keyframeSource: "animations/mixamorig_RightForeArm_position_4.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightForeArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightForeArm_rotation_4.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHand
            property: "position"
            keyframeSource: "animations/mixamorig_RightHand_position_4.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHand
            property: "rotation"
            Keyframe {
                frame: 33.3333
                value: Qt.quaternion(0.993055, 0.0943754, -0.00614171, 0.0699874)
            }
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky1
            property: "position"
            Keyframe {
                frame: 33.3333
                value: Qt.vector3d(-8.07668, -0.488446, -3.80601)
            }
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky1
            property: "rotation"
            Keyframe {
                frame: 33.3333
                value: Qt.quaternion(0.941153, -0.021872, -0.00244399, 0.337264)
            }
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky2
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandPinky2_position_4.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky2_rotation_4.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky3
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandPinky3_position_4.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky3_rotation_4.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky4
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandPinky4_position_4.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky4_rotation_4.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing1
            property: "rotation"
            Keyframe {
                frame: 33.3333
                value: Qt.quaternion(0.943655, -0.0154257, -0.0190865, 0.33002)
            }
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing2
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandRing2_position_4.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing2_rotation_4.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing3
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandRing3_position_4.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing3_rotation_4.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing4
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandRing4_position_4.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing4_rotation_4.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle1
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandMiddle1_position_4.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle1
            property: "rotation"
            Keyframe {
                frame: 33.3333
                value: Qt.quaternion(0.982754, -0.00798209, -0.00921043, 0.184515)
            }
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle2
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandMiddle2_position_4.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle2_rotation_4.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle3
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandMiddle3_position_4.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle3_rotation_4.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle4
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandMiddle4_position_4.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle4_rotation_4.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex1
            property: "position"
            Keyframe {
                frame: 33.3333
                value: Qt.vector3d(-9.10829, -0.516777, 2.26011)
            }
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex1
            property: "rotation"
            Keyframe {
                frame: 33.3333
                value: Qt.quaternion(0.986034, -0.00254976, -0.0283576, 0.164093)
            }
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex2
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandIndex2_position_4.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex2_rotation_4.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex3
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandIndex3_position_4.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex3_rotation_4.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex4
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandIndex4_position_4.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex4_rotation_4.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb1
            property: "rotation"
            Keyframe {
                frame: 33.3333
                value: Qt.quaternion(0.987496, -0.112172, -0.10525, -0.0345293)
            }
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb2
            property: "rotation"
            Keyframe {
                frame: 33.3333
                value: Qt.quaternion(0.97393, 0.127452, -0.170103, -0.0792534)
            }
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb3
            property: "rotation"
            Keyframe {
                frame: 33.3333
                value: Qt.quaternion(0.980059, 0.0340556, -0.0301917, -0.193426)
            }
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb4_rotation_4.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftUpLeg
            property: "rotation"
            Keyframe {
                frame: 33.3333
                value: Qt.quaternion(0.988148, -0.071071, 0.114763, 0.0730851)
            }
        }
        KeyframeGroup {
            target: mixamorig_LeftLeg
            property: "position"
            Keyframe {
                frame: 33.3333
                value: Qt.vector3d(9.53674e-07, -44.3705, 0.284643)
            }
        }
        KeyframeGroup {
            target: mixamorig_LeftLeg
            property: "rotation"
            Keyframe {
                frame: 33.3333
                value: Qt.quaternion(0.99668, 0.066759, 0.0412765, 0.0216225)
            }
        }
        KeyframeGroup {
            target: mixamorig_LeftFoot
            property: "position"
            Keyframe {
                frame: 33.3333
                value: Qt.vector3d(-9.53674e-07, -44.4279, -2.98219)
            }
        }
        KeyframeGroup {
            target: mixamorig_LeftFoot
            property: "rotation"
            Keyframe {
                frame: 33.3333
                value: Qt.quaternion(0.996371, -0.0134527, 0.00447097, -0.0839308)
            }
        }
        KeyframeGroup {
            target: mixamorig_LeftToeBase
            property: "position"
            Keyframe {
                frame: 33.3333
                value: Qt.vector3d(-9.53674e-07, -8.72867, 10.7106)
            }
        }
        KeyframeGroup {
            target: mixamorig_LeftToeBase
            property: "rotation"
            Keyframe {
                frame: 33.3333
                value: Qt.quaternion(0.99999, 0.00225166, 2.63651e-05, -0.00390742)
            }
        }
        KeyframeGroup {
            target: mixamorig_LeftToe_End
            property: "rotation"
            Keyframe {
                frame: 33.3333
                value: Qt.quaternion(1, 2.32831e-10, 8.86757e-12, -5.82077e-11)
            }
        }
        KeyframeGroup {
            target: mixamorig_RightFoot
            property: "position"
            Keyframe {
                frame: 33.3333
                value: Qt.vector3d(1.90735e-06, -44.4277, -2.98379)
            }
        }
        KeyframeGroup {
            target: mixamorig_RightFoot
            property: "rotation"
            Keyframe {
                frame: 33.3333
                value: Qt.quaternion(0.996287, 0.00221274, -0.00432387, 0.0859596)
            }
        }
        KeyframeGroup {
            target: mixamorig_RightToeBase
            property: "rotation"
            Keyframe {
                frame: 33.3333
                value: Qt.quaternion(0.999994, 0.00178086, -4.52496e-05, 0.00308474)
            }
        }
        KeyframeGroup {
            target: mixamorig_RightToe_End
            property: "position"
            Keyframe {
                frame: 33.3333
                value: Qt.vector3d(-3.8147e-06, -0.00067806, 9.27812)
            }
        }
        KeyframeGroup {
            target: mixamorig_RightToe_End
            property: "rotation"
            Keyframe {
                frame: 33.3333
                value: Qt.quaternion(1, 5.82077e-11, -3.77891e-11, -1.66418e-11)
            }
        }
    }
    Timeline {
        id: sneak_pose_timeline
        objectName: "sneak_pose"
        property real framesPerSecond: 1000
        startFrame: 0
        endFrame: 67
        currentFrame: 0
        enabled: true
        animations: TimelineAnimation {
            duration: 67
            from: 0
            to: 67
            running: true
            loops: Animation.Infinite
        }
        KeyframeGroup {
            target: mixamorig_RightEye
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightEye_rotation_5.qad"
        }
        KeyframeGroup {
            target: mixamorig_Hips
            property: "position"
            keyframeSource: "animations/mixamorig_Hips_position_5.qad"
        }
        KeyframeGroup {
            target: mixamorig_Hips
            property: "rotation"
            keyframeSource: "animations/mixamorig_Hips_rotation_5.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine
            property: "position"
            keyframeSource: "animations/mixamorig_Spine_position_5.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine_rotation_5.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine1
            property: "position"
            keyframeSource: "animations/mixamorig_Spine1_position_5.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine1
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine1_rotation_5.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine2
            property: "position"
            keyframeSource: "animations/mixamorig_Spine2_position_5.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine2
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine2_rotation_5.qad"
        }
        KeyframeGroup {
            target: mixamorig_Neck
            property: "position"
            keyframeSource: "animations/mixamorig_Neck_position_5.qad"
        }
        KeyframeGroup {
            target: mixamorig_Neck
            property: "rotation"
            Keyframe {
                frame: 33.3333
                value: Qt.quaternion(0.993616, -0.10971, -0.0101135, 0.0242481)
            }
        }
        KeyframeGroup {
            target: mixamorig_Head
            property: "position"
            keyframeSource: "animations/mixamorig_Head_position_5.qad"
        }
        KeyframeGroup {
            target: mixamorig_Head
            property: "rotation"
            keyframeSource: "animations/mixamorig_Head_rotation_5.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightLeg
            property: "position"
            keyframeSource: "animations/mixamorig_RightLeg_position_5.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightLeg_rotation_5.qad"
        }
        KeyframeGroup {
            target: mixamorig_HeadTop_End
            property: "position"
            keyframeSource: "animations/mixamorig_HeadTop_End_position_5.qad"
        }
        KeyframeGroup {
            target: mixamorig_HeadTop_End
            property: "rotation"
            keyframeSource: "animations/mixamorig_HeadTop_End_rotation_5.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightUpLeg
            property: "position"
            keyframeSource: "animations/mixamorig_RightUpLeg_position_5.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightUpLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightUpLeg_rotation_5.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftEye
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftEye_rotation_5.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftShoulder
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftShoulder_rotation_5.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftArm
            property: "position"
            keyframeSource: "animations/mixamorig_LeftArm_position_5.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftArm_rotation_5.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftForeArm
            property: "position"
            keyframeSource: "animations/mixamorig_LeftForeArm_position_5.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftForeArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftForeArm_rotation_5.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHand
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHand_position_5.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHand
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHand_rotation_5.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb1
            property: "rotation"
            Keyframe {
                frame: 33.3333
                value: Qt.quaternion(0.984619, -0.00283487, -0.0528102, 0.166519)
            }
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb2
            property: "rotation"
            Keyframe {
                frame: 33.3333
                value: Qt.quaternion(0.960201, 0.159284, 0.227559, 0.0293136)
            }
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb3
            property: "rotation"
            Keyframe {
                frame: 33.3333
                value: Qt.quaternion(0.998967, 0.0282314, -0.00953635, 0.0343204)
            }
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb4_rotation_5.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex1
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandIndex1_position_5.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex1
            property: "rotation"
            Keyframe {
                frame: 33.3333
                value: Qt.quaternion(0.978029, -0.00410604, 0.0390825, -0.204733)
            }
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex2
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandIndex2_position_5.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex2_rotation_5.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex3
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandIndex3_position_5.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex3_rotation_5.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex4
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandIndex4_position_5.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex4_rotation_5.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle1
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandMiddle1_position_5.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle1
            property: "rotation"
            Keyframe {
                frame: 33.3333
                value: Qt.quaternion(0.9728, 0.00435814, 0.0789072, -0.217748)
            }
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle2
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandMiddle2_position_5.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle2_rotation_5.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle3
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandMiddle3_position_5.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle3_rotation_5.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle4
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandMiddle4_position_5.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle4_rotation_5.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing1
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandRing1_position_5.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing1
            property: "rotation"
            Keyframe {
                frame: 33.3333
                value: Qt.quaternion(0.951502, 0.00339469, 0.0786445, -0.297403)
            }
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing2
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandRing2_position_5.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing2_rotation_5.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing3
            property: "position"
            Keyframe {
                frame: 33.3333
                value: Qt.vector3d(2.93768, -3.13685e-05, -5.68765e-06)
            }
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing3_rotation_5.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing4
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandRing4_position_5.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing4_rotation_5.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky1
            property: "position"
            Keyframe {
                frame: 33.3333
                value: Qt.vector3d(8.07779, -0.488654, -3.80607)
            }
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky1
            property: "rotation"
            Keyframe {
                frame: 33.3333
                value: Qt.quaternion(0.917116, -0.0142231, 0.11434, -0.381606)
            }
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky2
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandPinky2_position_5.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky2_rotation_5.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky3
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandPinky3_position_5.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky3_rotation_5.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky4
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandPinky4_position_5.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky4_rotation_5.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightShoulder
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightShoulder_rotation_5.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightArm
            property: "position"
            keyframeSource: "animations/mixamorig_RightArm_position_5.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightArm_rotation_5.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightForeArm
            property: "position"
            keyframeSource: "animations/mixamorig_RightForeArm_position_5.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightForeArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightForeArm_rotation_5.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHand
            property: "position"
            keyframeSource: "animations/mixamorig_RightHand_position_5.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHand
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHand_rotation_5.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky1
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandPinky1_position_5.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky1
            property: "rotation"
            Keyframe {
                frame: 33.3333
                value: Qt.quaternion(0.941153, -0.021872, -0.00244399, 0.337264)
            }
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky2
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandPinky2_position_5.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky2_rotation_5.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky3
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandPinky3_position_5.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky3_rotation_5.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky4
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandPinky4_position_5.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky4_rotation_5.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing1
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandRing1_position_5.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing1
            property: "rotation"
            Keyframe {
                frame: 33.3333
                value: Qt.quaternion(0.943655, -0.0154257, -0.0190865, 0.33002)
            }
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing2
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandRing2_position_5.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing2_rotation_5.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing3
            property: "position"
            Keyframe {
                frame: 33.3333
                value: Qt.vector3d(-2.93767, -4.28126e-05, -4.04967e-05)
            }
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing3_rotation_5.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing4
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandRing4_position_5.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing4_rotation_5.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle1
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandMiddle1_position_5.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle1
            property: "rotation"
            Keyframe {
                frame: 33.3333
                value: Qt.quaternion(0.982754, -0.00798209, -0.00921043, 0.184515)
            }
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle2
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandMiddle2_position_5.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle2_rotation_5.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle3
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandMiddle3_position_5.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle3_rotation_5.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle4
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandMiddle4_position_5.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle4_rotation_5.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex1
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandIndex1_position_5.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex1
            property: "rotation"
            Keyframe {
                frame: 33.3333
                value: Qt.quaternion(0.986034, -0.00254976, -0.0283576, 0.164093)
            }
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex2
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandIndex2_position_5.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex2_rotation_5.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex3
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandIndex3_position_5.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex3_rotation_5.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex4
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandIndex4_position_5.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex4_rotation_5.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb1
            property: "rotation"
            Keyframe {
                frame: 33.3333
                value: Qt.quaternion(0.987496, -0.112172, -0.10525, -0.0345293)
            }
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb2
            property: "rotation"
            Keyframe {
                frame: 33.3333
                value: Qt.quaternion(0.97393, 0.127452, -0.170103, -0.0792534)
            }
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb3
            property: "rotation"
            Keyframe {
                frame: 33.3333
                value: Qt.quaternion(0.980059, 0.0340556, -0.0301917, -0.193426)
            }
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb4
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandThumb4_position_5.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb4_rotation_5.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftUpLeg
            property: "position"
            keyframeSource: "animations/mixamorig_LeftUpLeg_position_5.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftUpLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftUpLeg_rotation_5.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftLeg
            property: "position"
            keyframeSource: "animations/mixamorig_LeftLeg_position_5.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftLeg_rotation_5.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftFoot
            property: "position"
            keyframeSource: "animations/mixamorig_LeftFoot_position_5.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftFoot
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftFoot_rotation_5.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftToeBase
            property: "position"
            keyframeSource: "animations/mixamorig_LeftToeBase_position_5.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftToeBase
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftToeBase_rotation_5.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftToe_End
            property: "position"
            keyframeSource: "animations/mixamorig_LeftToe_End_position_5.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftToe_End
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftToe_End_rotation_5.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightFoot
            property: "position"
            keyframeSource: "animations/mixamorig_RightFoot_position_5.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightFoot
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightFoot_rotation_5.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightToeBase
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightToeBase_rotation_5.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightToe_End
            property: "position"
            Keyframe {
                frame: 33.3333
                value: Qt.vector3d(-3.8147e-06, -0.00067806, 9.27812)
            }
        }
        KeyframeGroup {
            target: mixamorig_RightToe_End
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightToe_End_rotation_5.qad"
        }
    }
    Timeline {
        id: walk_timeline
        objectName: "walk"
        property real framesPerSecond: 1000
        startFrame: 0
        endFrame: 967
        currentFrame: 0
        enabled: true
        animations: TimelineAnimation {
            duration: 967
            from: 0
            to: 967
            running: true
            loops: Animation.Infinite
        }
        KeyframeGroup {
            target: mixamorig_RightEye
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightEye_rotation_6.qad"
        }
        KeyframeGroup {
            target: mixamorig_Hips
            property: "position"
            keyframeSource: "animations/mixamorig_Hips_position_6.qad"
        }
        KeyframeGroup {
            target: mixamorig_Hips
            property: "rotation"
            keyframeSource: "animations/mixamorig_Hips_rotation_6.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine
            property: "position"
            keyframeSource: "animations/mixamorig_Spine_position_6.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine_rotation_6.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine1
            property: "position"
            keyframeSource: "animations/mixamorig_Spine1_position_6.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine1
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine1_rotation_6.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine2
            property: "position"
            keyframeSource: "animations/mixamorig_Spine2_position_6.qad"
        }
        KeyframeGroup {
            target: mixamorig_Spine2
            property: "rotation"
            keyframeSource: "animations/mixamorig_Spine2_rotation_6.qad"
        }
        KeyframeGroup {
            target: mixamorig_Neck
            property: "position"
            keyframeSource: "animations/mixamorig_Neck_position_6.qad"
        }
        KeyframeGroup {
            target: mixamorig_Neck
            property: "rotation"
            keyframeSource: "animations/mixamorig_Neck_rotation_6.qad"
        }
        KeyframeGroup {
            target: mixamorig_Head
            property: "position"
            keyframeSource: "animations/mixamorig_Head_position_6.qad"
        }
        KeyframeGroup {
            target: mixamorig_Head
            property: "rotation"
            keyframeSource: "animations/mixamorig_Head_rotation_6.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightLeg
            property: "position"
            keyframeSource: "animations/mixamorig_RightLeg_position_6.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightLeg_rotation_6.qad"
        }
        KeyframeGroup {
            target: mixamorig_HeadTop_End
            property: "position"
            keyframeSource: "animations/mixamorig_HeadTop_End_position_6.qad"
        }
        KeyframeGroup {
            target: mixamorig_HeadTop_End
            property: "rotation"
            keyframeSource: "animations/mixamorig_HeadTop_End_rotation_6.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightUpLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightUpLeg_rotation_6.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftEye
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftEye_rotation_6.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftShoulder
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftShoulder_rotation_6.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftArm
            property: "position"
            keyframeSource: "animations/mixamorig_LeftArm_position_6.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftArm_rotation_6.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftForeArm
            property: "position"
            keyframeSource: "animations/mixamorig_LeftForeArm_position_6.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftForeArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftForeArm_rotation_6.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHand
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHand_position_6.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHand
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHand_rotation_6.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb1_rotation_6.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb2_rotation_6.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb3_rotation_6.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb4
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandThumb4_position_6.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandThumb4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandThumb4_rotation_6.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex1
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandIndex1_position_6.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex1_rotation_6.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex2
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandIndex2_position_6.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex2_rotation_6.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex3
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandIndex3_position_6.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex3_rotation_6.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex4
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandIndex4_position_6.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandIndex4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandIndex4_rotation_6.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle1
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandMiddle1_position_6.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle1_rotation_6.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle2
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandMiddle2_position_6.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle2_rotation_6.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle3
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandMiddle3_position_6.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle3_rotation_6.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle4
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandMiddle4_position_6.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandMiddle4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandMiddle4_rotation_6.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing1
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandRing1_position_6.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing1_rotation_6.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing2
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandRing2_position_6.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing2_rotation_6.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing3
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandRing3_position_6.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing3_rotation_6.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing4
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandRing4_position_6.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandRing4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandRing4_rotation_6.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky1
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandPinky1_position_6.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky1
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky1_rotation_6.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky2
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandPinky2_position_6.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky2
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky2_rotation_6.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky3
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandPinky3_position_6.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky3
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky3_rotation_6.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky4
            property: "position"
            keyframeSource: "animations/mixamorig_LeftHandPinky4_position_6.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftHandPinky4
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftHandPinky4_rotation_6.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightShoulder
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightShoulder_rotation_6.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightArm
            property: "position"
            keyframeSource: "animations/mixamorig_RightArm_position_6.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightArm_rotation_6.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightForeArm
            property: "position"
            keyframeSource: "animations/mixamorig_RightForeArm_position_6.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightForeArm
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightForeArm_rotation_6.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHand
            property: "position"
            keyframeSource: "animations/mixamorig_RightHand_position_6.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHand
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHand_rotation_6.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky1
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandPinky1_position_6.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky1_rotation_6.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky2
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandPinky2_position_6.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky2_rotation_6.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky3
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandPinky3_position_6.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky3_rotation_6.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky4
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandPinky4_position_6.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandPinky4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandPinky4_rotation_6.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing1
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandRing1_position_6.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing1_rotation_6.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing2
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandRing2_position_6.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing2_rotation_6.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing3
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandRing3_position_6.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing3_rotation_6.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing4
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandRing4_position_6.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandRing4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandRing4_rotation_6.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle1
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandMiddle1_position_6.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle1_rotation_6.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle2
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandMiddle2_position_6.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle2_rotation_6.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle3
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandMiddle3_position_6.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle3_rotation_6.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle4
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandMiddle4_position_6.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandMiddle4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandMiddle4_rotation_6.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex1
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandIndex1_position_6.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex1_rotation_6.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex2
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandIndex2_position_6.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex2_rotation_6.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex3
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandIndex3_position_6.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex3_rotation_6.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex4
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandIndex4_position_6.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandIndex4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandIndex4_rotation_6.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb1
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb1_rotation_6.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb2
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb2_rotation_6.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb3
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandThumb3_position_6.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb3
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb3_rotation_6.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb4
            property: "position"
            keyframeSource: "animations/mixamorig_RightHandThumb4_position_6.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightHandThumb4
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightHandThumb4_rotation_6.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftUpLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftUpLeg_rotation_6.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftLeg
            property: "position"
            keyframeSource: "animations/mixamorig_LeftLeg_position_6.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftLeg
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftLeg_rotation_6.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftFoot
            property: "position"
            keyframeSource: "animations/mixamorig_LeftFoot_position_6.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftFoot
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftFoot_rotation_6.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftToeBase
            property: "position"
            keyframeSource: "animations/mixamorig_LeftToeBase_position_6.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftToeBase
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftToeBase_rotation_6.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftToe_End
            property: "position"
            keyframeSource: "animations/mixamorig_LeftToe_End_position_6.qad"
        }
        KeyframeGroup {
            target: mixamorig_LeftToe_End
            property: "rotation"
            keyframeSource: "animations/mixamorig_LeftToe_End_rotation_6.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightFoot
            property: "position"
            keyframeSource: "animations/mixamorig_RightFoot_position_6.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightFoot
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightFoot_rotation_6.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightToeBase
            property: "position"
            keyframeSource: "animations/mixamorig_RightToeBase_position_6.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightToeBase
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightToeBase_rotation_6.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightToe_End
            property: "position"
            keyframeSource: "animations/mixamorig_RightToe_End_position_6.qad"
        }
        KeyframeGroup {
            target: mixamorig_RightToe_End
            property: "rotation"
            keyframeSource: "animations/mixamorig_RightToe_End_rotation_6.qad"
        }
    }
}

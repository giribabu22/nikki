"""Eye/iris perception (eye openness, iris position, gaze estimate), each
consuming the SAME refine_landmarks=True FaceMesh landmark list
gestures.py's _run already computes every frame -- never a second
FaceMesh session or camera. Same "pure module, caller passes in the
landmark list" pattern as head_pose.py/head_gestures/, for the same
reasoning -- see docs/hci/facemesh-audit.md.
"""

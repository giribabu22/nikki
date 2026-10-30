"""Head-gesture classifiers (nod, shake, ...), each consuming a
head_motion_history.HeadMotionHistory window and producing a
gesture_event.GestureEvent -- never an action (mouse/keyboard) directly.
See nod.py's module docstring for the full pipeline and the reasoning
behind that separation.
"""

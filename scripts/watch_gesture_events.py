"""Manual smoke test: run gesture control against a real webcam and print
every gesture_event as it fires. Not part of the test suite -- there's no
camera in CI -- this is for eyeballing that pinch/drag/scroll/zoom/pause
gestures actually publish the right GestureEvent while you perform them in
front of the camera.

Usage: python scripts/watch_gesture_events.py
Ctrl+C to stop.
"""
import sys
import time

from PySide6.QtWidgets import QApplication

from nikki.core.bus import EventBus
from nikki.perception.gesture_event import GESTURE_EVENT
from nikki.perception.gestures import GestureController


def main() -> None:
    app = QApplication(sys.argv)
    bus = EventBus()

    def on_gesture_event(event) -> None:
        print(f"{event.gesture:<12} source={event.source:<5} conf={event.confidence:.2f} "
              f"pos={event.position} hand={event.hand}")

    bus.subscribe(GESTURE_EVENT, on_gesture_event)

    controller = GestureController()
    controller.attach_bus(bus)
    controller.start()
    print("Gesture control running -- pinch/drag/scroll/zoom/open-palm in front of the camera. Ctrl+C to stop.")

    try:
        app.exec()
    except KeyboardInterrupt:
        pass
    finally:
        controller.stop()


if __name__ == "__main__":
    main()

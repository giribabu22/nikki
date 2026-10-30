"""Battery commentary. Unchanged from the original -- psutil is already
cross-platform and had nothing to do with Selenium."""
from __future__ import annotations

import random

import psutil

from nikki.interaction import tts

_CHARGING = [
    "the charger is plugged in.",
    "you've got it on charge.",
]
_UNPLUGGED = [
    "the charger's been unplugged.",
    "you're running on battery now.",
]
_LOW = [
    "my battery is running low, could you find a charger?",
    "I'm in need of a charger, my battery is critically low.",
]
_FULL = [
    "my battery is fully charged, you can unplug the charger now.",
]


class BatteryMonitor:
    def __init__(self) -> None:
        self._plugged: bool | None = None
        self._low_warned = False
        self._full_warned = False

    def check(self) -> None:
        battery = psutil.sensors_battery()
        if battery is None:
            return
        percent = int(battery.percent)

        if self._plugged is None:
            self._plugged = battery.power_plugged
        elif battery.power_plugged != self._plugged:
            self._plugged = battery.power_plugged
            self._full_warned = False  # unplugging resets the full-charge notice
            phrase = random.choice(_CHARGING if self._plugged else _UNPLUGGED)
            tts.say(f"Battery at {percent} percent, {phrase}")

        if not battery.power_plugged and percent <= 15 and not self._low_warned:
            tts.say(f"{percent} percent battery. {random.choice(_LOW)}")
            self._low_warned = True
        elif percent > 20:
            self._low_warned = False

        # Say it once per charging cycle -- before this dedupe, a laptop
        # parked at 100% got reminded every 60s background tick, all day.
        if battery.power_plugged and percent >= 100 and not self._full_warned:
            tts.say(random.choice(_FULL))
            self._full_warned = True

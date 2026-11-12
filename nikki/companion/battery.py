"""Battery commentary: only when the charge matters to you.

Plugging in or unplugging is something you just did, so she doesn't
narrate it unless the charge is low enough to be worth a word. "Fully
charged" is only said after a charge she actually saw happen, not when
the laptop was already sitting at 100% when she started.
"""
from __future__ import annotations

import random
import time

import psutil

from nikki.interaction import tts

# Plugging in below this is worth a "good call"; above it, silence.
_MENTION_PLUG_IN_BELOW = 30
# Unplugging at or below this is worth a heads-up; above it, silence.
_MENTION_UNPLUG_AT_OR_BELOW = 40
_LOW_AT_OR_BELOW = 15

_CHARGING = [
    "Good call plugging in, the battery was down to {percent} percent.",
    "Charging now. It was at {percent} percent.",
]
_UNPLUGGED = [
    "Running on battery now, and it's at {percent} percent.",
    "Off the charger with {percent} percent left.",
]
_LOW = [
    "The battery's down to {percent} percent. Could you plug in the charger?",
    "Only {percent} percent battery left. Time to find the charger.",
]
_FULL = [
    "By the way, the battery's fully charged. You can unplug the charger whenever.",
]
# The full-charge note is routine: it waits until she hasn't spoken for this
# long, instead of tacking itself onto the end of whatever she just said.
_LULL_S = 30.0


class BatteryMonitor:
    def __init__(self) -> None:
        self._plugged: bool | None = None
        self._low_warned = False
        self._full_warned = False
        self._saw_charging = False  # plugged in below 100% during this charging cycle

    def check(self) -> None:
        battery = psutil.sensors_battery()
        if battery is None:
            return
        percent = int(battery.percent)

        if self._plugged is None:
            self._plugged = battery.power_plugged
        elif battery.power_plugged != self._plugged:
            self._plugged = battery.power_plugged
            self._full_warned = False  # a new charging cycle
            self._saw_charging = False
            if self._plugged and percent < _MENTION_PLUG_IN_BELOW:
                tts.say(random.choice(_CHARGING).format(percent=percent))
            elif not self._plugged and _LOW_AT_OR_BELOW < percent <= _MENTION_UNPLUG_AT_OR_BELOW:
                tts.say(random.choice(_UNPLUGGED).format(percent=percent))

        if not battery.power_plugged and percent <= _LOW_AT_OR_BELOW and not self._low_warned:
            tts.say(random.choice(_LOW).format(percent=percent))
            self._low_warned = True
        elif percent > 20:
            self._low_warned = False

        if battery.power_plugged and percent < 100:
            self._saw_charging = True
        # Once per charging cycle she watched happen -- before this dedupe, a
        # laptop parked at 100% got reminded every 60s background tick, all day.
        if (
            battery.power_plugged and percent >= 100 and self._saw_charging
            and not self._full_warned and self._lull()
        ):
            tts.say(random.choice(_FULL))
            self._full_warned = True

    @staticmethod
    def _lull() -> bool:
        """Nothing being said and nothing said lately (the next 60s tick retries)."""
        return not tts.is_busy() and time.monotonic() - tts.last_said_at >= _LULL_S

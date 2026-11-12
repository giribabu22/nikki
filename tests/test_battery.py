"""Tests for nikki/companion/battery.py -- BatteryMonitor's state machine
(plug/unplug transitions, low/full-charge once-per-cycle warnings), driven
against a mocked psutil.sensors_battery() so nothing depends on real
hardware."""
from types import SimpleNamespace

from nikki.companion import battery


def _battery(percent: float, plugged: bool):
    return SimpleNamespace(percent=percent, power_plugged=plugged)


def test_no_battery_sensor_is_a_noop(monkeypatch):
    monkeypatch.setattr(battery.psutil, "sensors_battery", lambda: None)
    monitor = battery.BatteryMonitor()
    monitor.check()  # must not raise


def test_first_check_seeds_plugged_state_silently(monkeypatch):
    said = []
    monkeypatch.setattr(battery.tts, "say", lambda text: said.append(text))
    monkeypatch.setattr(battery.psutil, "sensors_battery", lambda: _battery(50, True))
    monitor = battery.BatteryMonitor()
    monitor.check()
    assert said == []
    assert monitor._plugged is True


def test_unplugging_with_plenty_of_charge_is_silent(monkeypatch):
    # Live log: "Battery at 100 percent, you're running on battery now."
    said = []
    monkeypatch.setattr(battery.tts, "say", lambda text: said.append(text))
    monitor = battery.BatteryMonitor()
    monkeypatch.setattr(battery.psutil, "sensors_battery", lambda: _battery(100, True))
    monitor.check()  # seed
    monkeypatch.setattr(battery.psutil, "sensors_battery", lambda: _battery(100, False))
    monitor.check()
    assert said == []


def test_unplugging_on_a_lowish_battery_speaks_once(monkeypatch):
    said = []
    monkeypatch.setattr(battery.tts, "say", lambda text: said.append(text))
    monitor = battery.BatteryMonitor()
    monkeypatch.setattr(battery.psutil, "sensors_battery", lambda: _battery(36, True))
    monitor.check()  # seed
    monkeypatch.setattr(battery.psutil, "sensors_battery", lambda: _battery(35, False))
    monitor.check()
    monitor.check()
    assert len(said) == 1
    assert "35 percent" in said[0]  # the current reading, not the seeded one


def test_plugging_in_with_plenty_of_charge_is_silent(monkeypatch):
    said = []
    monkeypatch.setattr(battery.tts, "say", lambda text: said.append(text))
    monitor = battery.BatteryMonitor()
    monkeypatch.setattr(battery.psutil, "sensors_battery", lambda: _battery(50, False))
    monitor.check()  # seed
    monkeypatch.setattr(battery.psutil, "sensors_battery", lambda: _battery(51, True))
    monitor.check()
    assert said == []


def test_plugging_in_on_a_low_battery_speaks_once(monkeypatch):
    said = []
    monkeypatch.setattr(battery.tts, "say", lambda text: said.append(text))
    monitor = battery.BatteryMonitor()
    monkeypatch.setattr(battery.psutil, "sensors_battery", lambda: _battery(22, False))
    monitor.check()  # seed
    monkeypatch.setattr(battery.psutil, "sensors_battery", lambda: _battery(22, True))
    monitor.check()
    assert len(said) == 1
    assert "22 percent" in said[0]


def test_unchanged_plug_state_says_nothing(monkeypatch):
    said = []
    monkeypatch.setattr(battery.tts, "say", lambda text: said.append(text))
    monitor = battery.BatteryMonitor()
    monkeypatch.setattr(battery.psutil, "sensors_battery", lambda: _battery(50, True))
    monitor.check()
    monitor.check()
    monitor.check()
    assert said == []


def test_low_battery_warns_once(monkeypatch):
    said = []
    monkeypatch.setattr(battery.tts, "say", lambda text: said.append(text))
    monitor = battery.BatteryMonitor()
    monkeypatch.setattr(battery.psutil, "sensors_battery", lambda: _battery(15, False))
    monitor.check()  # seed + low warning (15 <= 15)
    assert len(said) == 1
    assert "low" in said[0] or "charger" in said[0]
    said.clear()
    monkeypatch.setattr(battery.psutil, "sensors_battery", lambda: _battery(14, False))
    monitor.check()  # still low, but already warned -- no repeat
    assert said == []


def test_low_warning_resets_above_20_percent(monkeypatch):
    said = []
    monkeypatch.setattr(battery.tts, "say", lambda text: said.append(text))
    monitor = battery.BatteryMonitor()
    monkeypatch.setattr(battery.psutil, "sensors_battery", lambda: _battery(10, False))
    monitor.check()
    said.clear()
    monkeypatch.setattr(battery.psutil, "sensors_battery", lambda: _battery(25, False))
    monitor.check()  # crosses back above 20 -- resets the low-warned flag
    monkeypatch.setattr(battery.psutil, "sensors_battery", lambda: _battery(10, False))
    monitor.check()  # low again -- must warn again since it reset
    assert any("low" in s or "charger" in s for s in said)


def test_full_charge_warns_once_per_charging_cycle(monkeypatch):
    said = []
    monkeypatch.setattr(battery.tts, "say", lambda text: said.append(text))
    monitor = battery.BatteryMonitor()
    monkeypatch.setattr(battery.psutil, "sensors_battery", lambda: _battery(90, True))
    monitor.check()  # seed
    said.clear()
    monkeypatch.setattr(battery.psutil, "sensors_battery", lambda: _battery(100, True))
    monitor.check()
    assert len(said) == 1
    assert "fully charged" in said[0]
    said.clear()
    monitor.check()  # still at 100%, still plugged -- no repeat
    monitor.check()
    assert said == []


def test_already_full_at_startup_is_not_announced(monkeypatch):
    # Live log: started at 100% on the charger -> "fully charged, you can
    # unplug" two minutes later, about a charge she never saw.
    said = []
    monkeypatch.setattr(battery.tts, "say", lambda text: said.append(text))
    monkeypatch.setattr(battery.tts, "last_said_at", battery.time.monotonic() - battery._LULL_S - 1)
    monitor = battery.BatteryMonitor()
    monkeypatch.setattr(battery.psutil, "sensors_battery", lambda: _battery(100, True))
    monitor.check()
    monitor.check()
    assert said == []


def test_full_charge_warning_resets_after_unplug_replug(monkeypatch):
    said = []
    monkeypatch.setattr(battery.tts, "say", lambda text: said.append(text))
    monkeypatch.setattr(battery.tts, "last_said_at", battery.time.monotonic() - battery._LULL_S - 1)
    monitor = battery.BatteryMonitor()
    monkeypatch.setattr(battery.psutil, "sensors_battery", lambda: _battery(95, True))
    monitor.check()  # seed, charging
    monkeypatch.setattr(battery.psutil, "sensors_battery", lambda: _battery(100, True))
    monitor.check()
    assert any("fully charged" in s for s in said)
    said.clear()
    # Unplug, use it a while, replug and charge back up: a new cycle.
    monkeypatch.setattr(battery.psutil, "sensors_battery", lambda: _battery(90, False))
    monitor.check()
    monkeypatch.setattr(battery.psutil, "sensors_battery", lambda: _battery(90, True))
    monitor.check()
    monkeypatch.setattr(battery.psutil, "sensors_battery", lambda: _battery(100, True))
    monitor.check()
    assert any("fully charged" in s for s in said)


def test_full_charge_waits_for_a_lull_in_her_talking(monkeypatch):
    """Routine news doesn't get tacked onto the end of a reply: while she's
    talking (or just spoke) it waits for a later tick."""
    said = []
    monkeypatch.setattr(battery.tts, "say", lambda text: said.append(text))
    monitor = battery.BatteryMonitor()
    monkeypatch.setattr(battery.psutil, "sensors_battery", lambda: _battery(90, True))
    monitor.check()  # seed
    monkeypatch.setattr(battery.psutil, "sensors_battery", lambda: _battery(100, True))
    monkeypatch.setattr(battery.tts, "last_said_at", battery.time.monotonic())  # she just spoke
    monitor.check()
    assert said == []
    monkeypatch.setattr(battery.tts, "last_said_at", battery.time.monotonic() - battery._LULL_S - 1)
    monitor.check()
    assert len(said) == 1 and "fully charged" in said[0]

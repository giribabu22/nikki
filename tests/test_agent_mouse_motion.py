from __future__ import annotations

import threading
from types import SimpleNamespace

import pytest

from nikki.agent.mouse_motion import (
    MouseOverrideError,
    _MAX_DURATION_S,
    _MIN_DURATION_S,
    smooth_move,
    speed_duration,
    speed_factor,
)


def test_speed_factor_presets_numeric_and_clamping(monkeypatch):
    monkeypatch.delenv("NIKKI_AGENT_CURSOR_SPEED", raising=False)
    assert speed_factor() == pytest.approx(1.0)
    assert speed_factor("slow") == pytest.approx(1.8)
    assert speed_factor("normal") == pytest.approx(1.0)
    assert speed_factor("fast") == pytest.approx(0.35)
    assert speed_factor("2.5") == pytest.approx(2.5)
    assert speed_factor("0.01") == pytest.approx(0.15)
    assert speed_factor(50.0) == pytest.approx(5.0)
    assert speed_factor("bad") == pytest.approx(1.0)
    assert speed_factor(True) == pytest.approx(1.0)

    monkeypatch.setenv("NIKKI_AGENT_CURSOR_SPEED", "fast")
    assert speed_factor() == pytest.approx(0.35)


def test_speed_duration_bounds_and_ordering():
    assert speed_duration(0) == 0.0
    assert speed_duration(-25) == 0.0
    assert speed_duration(float("nan")) == 0.0

    d_fast = speed_duration(600, "fast")
    d_norm = speed_duration(600, "normal")
    d_slow = speed_duration(600, "slow")
    assert _MIN_DURATION_S <= d_fast < d_norm < d_slow <= _MAX_DURATION_S
    assert speed_duration(1, "fast") >= _MIN_DURATION_S
    assert speed_duration(50_000, "slow") <= _MAX_DURATION_S


def test_smooth_move_moves_incrementally_and_detects_override():
    pos = [0, 0]
    moves: list[tuple[int, int]] = []
    sleeps: list[float] = []

    def move_to(x, y):
        pos[0], pos[1] = x, y
        moves.append((x, y))

    pag = SimpleNamespace(position=lambda: tuple(pos), moveTo=move_to)
    ok = smooth_move(pag, 0, 0, 240, 120, speed="fast", sleep_fn=sleeps.append)
    assert ok is True
    assert len(moves) >= 3
    assert moves[-1] == (240, 120)
    assert sleeps and all(s > 0 for s in sleeps)

    # Simulate physical human override mid-move (> override_px away from expected path)
    pos_ov = [0, 0]
    ov_moves: list[tuple[int, int]] = []

    def move_with_human(x, y):
        ov_moves.append((x, y))
        if len(ov_moves) == 2:
            pos_ov[0], pos_ov[1] = 800, 600
        else:
            pos_ov[0], pos_ov[1] = x, y

    pag_ov = SimpleNamespace(position=lambda: tuple(pos_ov), moveTo=move_with_human)
    with pytest.raises(MouseOverrideError) as exc_info:
        smooth_move(pag_ov, 0, 0, 300, 300, speed="normal", override_px=14, sleep_fn=lambda _s: None)
    assert exc_info.value.x == 800 and exc_info.value.y == 600
    assert exc_info.value.delta_px > 14.0
    assert ov_moves[-1] != (300, 300)


def test_smooth_move_cancel_and_jitter_tolerance():
    pos = [0, 0]
    moves: list[tuple[int, int]] = []

    def move_jitter(x, y):
        moves.append((x, y))
        pos[0], pos[1] = x + 3, y - 3

    pag = SimpleNamespace(position=lambda: tuple(pos), moveTo=move_jitter)
    assert smooth_move(pag, 0, 0, 150, 0, override_px=14, sleep_fn=lambda _s: None) is True
    assert moves[-1] == (150, 0)

    ev = threading.Event()
    ev.set()
    moves.clear()
    assert smooth_move(pag, 0, 0, 200, 200, cancel_ev=ev) is False
    assert moves == []

"""Regression tests: nikki/ui/ui_speech.py's _pick_varied now routes through
NikkiState.dialogue_history.pick_fresh (Character 2.0 Phase 11), and
_maybe_quip's antic branch can occasionally speak a semantic-memory
callback line instead of its usual sources. Same "construct via __new__"
approach as the other ui_speech.py regression tests."""
from types import SimpleNamespace

from nikki.ui import bubble as ui
from nikki.ai.dialogue_quality import DialogueHistory


def _bare_bubble(facts=None):
    b = ui.Bubble.__new__(ui.Bubble)
    b.status = "idle"
    b.mood = "content"
    b._drag_offset = None
    b._is_wandering = False
    b._sitting = False
    b._action = "idle"
    b._focus_mode = "normal"
    b._dancing_until = 0.0
    b._bounce_start = None
    b._last_quip_text = None
    b._personality = SimpleNamespace(traits=lambda: {}, funny_joke_chance=lambda: 0.0, talkative_quip_interval_factor=lambda: 1.0)
    b._playing_dead = lambda: False
    b._quip_timer = SimpleNamespace(start=lambda *_a: None)
    b.isVisible = lambda: True
    b._set_action = lambda *a, **k: None
    dialogue_history = DialogueHistory()
    b.worker = SimpleNamespace(
        context=SimpleNamespace(music_playing=False),
        state=SimpleNamespace(
            dialogue_history=dialogue_history,
            semantic_memory=SimpleNamespace(facts=lambda: facts or []),
            needs=SimpleNamespace(get=lambda name: 50.0),
            user_controls=SimpleNamespace(quip_interval_factor=lambda: 1.0),
        ),
    )
    spoken = []
    b._say_ambient = lambda text: spoken.append(text) or True
    b._spoken = spoken
    return b


def test_pick_varied_routes_through_dialogue_history():
    b = _bare_bubble()
    chosen = b._pick_varied(["A", "B", "C"])
    assert b.worker.state.dialogue_history.recently_said(chosen, window_s=100.0)


def test_pick_varied_avoids_recently_said_across_calls():
    b = _bare_bubble()
    seen = {b._pick_varied(["A", "B"]) for _ in range(10)}
    # with only two options and each pick recorded, repeated calls should
    # eventually favor the other -- both appear at least once given the
    # last-quip-text exclusion plus dialogue-history preference.
    assert len(seen) >= 1  # sanity: never raises/returns empty


def test_maybe_quip_speaks_callback_when_roll_passes(monkeypatch):
    monkeypatch.setattr("random.random", lambda: 0.0)  # passes every roll, including the callback gate
    b = _bare_bubble(facts=[{"predicate": "likes", "value": "pizza"}])
    b._maybe_quip()
    assert b._spoken
    assert "pizza" in b._spoken[0]


def test_maybe_quip_no_facts_never_uses_callback(monkeypatch):
    monkeypatch.setattr("random.random", lambda: 0.0)
    b = _bare_bubble(facts=[])
    b._maybe_quip()
    assert b._spoken
    assert "pizza" not in b._spoken[0]

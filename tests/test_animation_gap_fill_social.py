"""Tests for the Character 2.0 Phase 12 gap-fill social/emotion poses --
sad (the "ignored" reaction's sulk animation, preferring the real droop
clip over the plain bow fallback), thank_you (_on_praise), tease
(_on_chase_caught, mischievous-trait-gated), apology (_on_teased +
_maybe_fire_apology, the new trigger state a grumpy mood resolving after a
"teased" burst needs), and stretch (_maybe_quip's idle-antic flourish).
Same "construct via __new__, no real Qt widgets" approach as the other
ui_*.py regression tests -- _set_action/_execute_reaction/_on_praise/etc.
are the real bound methods (pure attribute assignment / already-tested
logic), not stubs, except _say_ambient which is stubbed to avoid pulling
in the full TTS/threading machinery that isn't the point of these tests."""
from types import SimpleNamespace

from nikki.avatar import sprites
from nikki.ui import bubble as ui


def _bare_bubble(**overrides):
    b = ui.Bubble.__new__(ui.Bubble)
    b.status = "idle"
    b.mood = "content"
    b._drag_offset = None
    b._is_wandering = False
    b._action = "idle"
    b._action_frames = []
    b._frame_index = 0
    b._frame_elapsed_ms = 0.0
    b._on_action_done = None
    b._personality = SimpleNamespace(traits=lambda: {})
    b._last_reaction = {}
    b._bounce_start = None
    b._celebrating_until = 0.0
    b._dying_until = 0.0
    b._dancing_until = 0.0
    b._last_teased_at = 0.0
    b._say_ambient = lambda *a, **k: None
    b.worker = SimpleNamespace(
        bus=SimpleNamespace(publish=lambda *a, **k: None),
        state=SimpleNamespace(muted=False),
        context=SimpleNamespace(focus_mode="normal"),
    )
    for key, value in overrides.items():
        setattr(b, key, value)
    return b


# -- "sad" (sulk animation) --------------------------------------------------


def test_sulk_prefers_sad_when_available(monkeypatch):
    monkeypatch.setattr(sprites, "SAD", ["r12_c0.png"])
    b = _bare_bubble()
    b._execute_reaction({"lines": ["Aw..."], "animation": "sulk"}, {})
    assert b._action == "sad"
    assert b._action_frames is sprites.SAD


def test_sulk_falls_back_to_bow_when_sad_unavailable(monkeypatch):
    monkeypatch.setattr(sprites, "SAD", [])
    monkeypatch.setattr(sprites, "BOW", ["r7_c0.png"])
    b = _bare_bubble()
    b._execute_reaction({"lines": ["Aw..."], "animation": "sulk"}, {})
    assert b._action == "bow"
    assert b._action_frames is sprites.BOW


# -- "thank_you" (_on_praise) -------------------------------------------------


def test_on_praise_plays_thank_you_when_idle(monkeypatch):
    monkeypatch.setattr(sprites, "THANK_YOU", ["r13_c0.png"])
    b = _bare_bubble(status="idle", _drag_offset=None, _is_wandering=False)
    b._on_praise()
    assert b._action == "thank_you"
    assert b._action_frames is sprites.THANK_YOU


def test_on_praise_noop_without_thank_you_frames(monkeypatch):
    monkeypatch.setattr(sprites, "THANK_YOU", [])
    b = _bare_bubble()
    b._on_praise()
    assert b._action == "idle"


def test_on_praise_skipped_while_not_idle(monkeypatch):
    monkeypatch.setattr(sprites, "THANK_YOU", ["r13_c0.png"])
    b = _bare_bubble(status="listening")
    b._on_praise()
    assert b._action == "idle"


# -- "tease" (_on_chase_caught) -----------------------------------------------


def test_on_chase_caught_plays_tease_when_roll_passes(monkeypatch):
    monkeypatch.setattr(sprites, "TEASE", ["r14_c0.png"])
    monkeypatch.setattr("random.random", lambda: 0.0)
    b = _bare_bubble()
    b._on_chase_caught()
    assert b._action == "tease"
    assert b._action_frames is sprites.TEASE


def test_on_chase_caught_noop_when_roll_fails(monkeypatch):
    monkeypatch.setattr(sprites, "TEASE", ["r14_c0.png"])
    monkeypatch.setattr("random.random", lambda: 0.999)
    b = _bare_bubble()
    b._on_chase_caught()
    assert b._action == "idle"


def test_on_chase_caught_noop_without_tease_frames(monkeypatch):
    monkeypatch.setattr(sprites, "TEASE", [])
    monkeypatch.setattr("random.random", lambda: 0.0)
    b = _bare_bubble()
    b._on_chase_caught()
    assert b._action == "idle"


def test_on_chase_caught_mischievous_trait_raises_the_chance(monkeypatch):
    monkeypatch.setattr(sprites, "TEASE", ["r14_c0.png"])
    monkeypatch.setattr("random.random", lambda: 0.65)  # above the 0.3 base, within 0.3+0.4*1.0
    b = _bare_bubble(_personality=SimpleNamespace(traits=lambda: {"mischievous": 1.0}))
    b._on_chase_caught()
    assert b._action == "tease"


# -- "apology" (_on_teased + _maybe_fire_apology) -----------------------------


def test_on_teased_records_the_timestamp(monkeypatch):
    monkeypatch.setattr("time.monotonic", lambda: 555.0)
    b = _bare_bubble()
    b._on_teased()
    assert b._last_teased_at == 555.0


def test_maybe_fire_apology_fires_when_grumpy_resolves_shortly_after_teased(monkeypatch):
    monkeypatch.setattr(sprites, "APOLOGY", ["r15_c0.png"])
    spoken = []
    b = _bare_bubble(_say_ambient=lambda text: spoken.append(text) or True, _last_teased_at=100.0)
    monkeypatch.setattr("time.monotonic", lambda: 200.0)  # within the 300s window
    b._maybe_fire_apology("grumpy", "content")
    assert b._action == "apology"
    assert spoken
    assert b._last_teased_at == 0.0  # cleared so it can't refire


def test_maybe_fire_apology_not_fired_when_teased_too_long_ago(monkeypatch):
    b = _bare_bubble(_last_teased_at=100.0)
    monkeypatch.setattr("time.monotonic", lambda: 1000.0)  # outside the 300s window
    b._maybe_fire_apology("grumpy", "content")
    assert b._action == "idle"
    assert b._last_teased_at == 0.0  # still cleared -- a stale timestamp is spent either way


def test_maybe_fire_apology_requires_a_grumpy_to_non_grumpy_transition(monkeypatch):
    b = _bare_bubble(_last_teased_at=100.0)
    monkeypatch.setattr("time.monotonic", lambda: 150.0)
    b._maybe_fire_apology("happy", "content")  # wasn't grumpy before -- not a candidate at all
    assert b._action == "idle"
    assert b._last_teased_at == 100.0  # untouched


def test_maybe_fire_apology_requires_actually_leaving_grumpy(monkeypatch):
    b = _bare_bubble(_last_teased_at=100.0)
    monkeypatch.setattr("time.monotonic", lambda: 150.0)
    b._maybe_fire_apology("grumpy", "grumpy")  # still grumpy -- hasn't resolved yet
    assert b._action == "idle"
    assert b._last_teased_at == 100.0


def test_maybe_fire_apology_only_fires_once_per_teased_burst(monkeypatch):
    monkeypatch.setattr(sprites, "APOLOGY", [])
    b = _bare_bubble(_last_teased_at=100.0)
    monkeypatch.setattr("time.monotonic", lambda: 150.0)
    b._maybe_fire_apology("grumpy", "content")
    assert b._last_teased_at == 0.0
    # A later grumpy->calm transition, without a fresh "teased", must not refire.
    b._maybe_fire_apology("grumpy", "happy")
    assert b._action == "idle"


# -- "stretch" (_maybe_quip's idle-antic flourish) ----------------------------


def _bare_bubble_for_quip(**overrides):
    from nikki.ui.ui_speech import _IDLE_ANTICS

    b = ui.Bubble.__new__(ui.Bubble)
    b.status = "idle"
    b.mood = "content"
    b._drag_offset = None
    b._is_wandering = False
    b._sitting = False
    b._action = "idle"
    b._action_frames = []
    b._frame_index = 0
    b._frame_elapsed_ms = 0.0
    b._on_action_done = None
    b._focus_mode = "normal"
    b._last_quip_text = None
    b._dying_until = 0.0
    b._dancing_until = 0.0
    b.isVisible = lambda: True
    b._personality = SimpleNamespace(
        traits=lambda: {}, funny_joke_chance=lambda: 0.0, talkative_quip_interval_factor=lambda: 1.0
    )
    b._say_ambient = lambda *a, **k: True
    b._pick_varied = lambda pool: pool[0]
    b._quip_timer = SimpleNamespace(start=lambda *a, **k: None)
    b.worker = SimpleNamespace(
        context=SimpleNamespace(music_playing=False, focus_mode="normal"),
        state=SimpleNamespace(
            semantic_memory=SimpleNamespace(facts=lambda: []),
            dialogue_history=SimpleNamespace(record=lambda *a, **k: None),
            needs=None,
            user_controls=SimpleNamespace(quip_interval_factor=lambda: 1.0),
        ),
    )
    for key, value in overrides.items():
        setattr(b, key, value)
    return b, _IDLE_ANTICS


def test_maybe_quip_stretch_line_plays_the_stretch_pose(monkeypatch):
    monkeypatch.setattr(sprites, "STRETCH", ["r16_c0.png"])
    # 3 rolls consumed on the way to _IDLE_ANTICS with empty facts/zero
    # funny_joke_chance (see _maybe_quip): antic-branch gate (<0.3, pass),
    # the funny_joke_chance elif (funny_joke_chance=0.0, so any roll >=0.0
    # fails it), the activity-branch gate (<0.6, fail) -> falls to _IDLE_ANTICS.
    rolls = iter([0.0, 1.0, 1.0])
    monkeypatch.setattr("random.random", lambda: next(rolls))
    b, idle_antics = _bare_bubble_for_quip()
    b._maybe_quip()
    assert b._last_quip_text == idle_antics[0]
    assert b._action == "stretch"
    assert b._action_frames is sprites.STRETCH


def test_maybe_quip_stretch_falls_back_to_bow_without_stretch_frames(monkeypatch):
    monkeypatch.setattr(sprites, "STRETCH", [])
    monkeypatch.setattr(sprites, "BOW", ["r7_c0.png"])
    rolls = iter([0.0, 1.0, 1.0])
    monkeypatch.setattr("random.random", lambda: next(rolls))
    b, idle_antics = _bare_bubble_for_quip()
    b._maybe_quip()
    assert b._last_quip_text == idle_antics[0]
    assert b._action == "bow"


def test_maybe_quip_other_antic_lines_still_use_bow_not_stretch(monkeypatch):
    monkeypatch.setattr(sprites, "STRETCH", ["r16_c0.png"])
    monkeypatch.setattr(sprites, "BOW", ["r7_c0.png"])
    # antic-branch gate (<0.3, pass), funny_joke_chance elif (fail), the
    # activity-branch gate (<0.6, pass this time) -> the activity line, not
    # _IDLE_ANTICS's stretch line.
    rolls = iter([0.0, 1.0, 0.0])
    monkeypatch.setattr("random.random", lambda: next(rolls))
    b, _idle_antics = _bare_bubble_for_quip()
    import nikki.companion.activities as activities_module

    monkeypatch.setattr(activities_module, "pick_activity", lambda traits, needs: {"lines": ["*does a little activity*"]})
    b._maybe_quip()
    assert b._action == "bow"  # not "stretch" -- only the specific stretch line gets the new pose

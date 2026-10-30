"""Character 2.0 Phase 15 (Testing Strategy) scenario tests -- the plan's
six named scenarios (section 19) were never written as discrete tests
despite strong unit coverage elsewhere. Each scenario below chains the 2-4
existing pure functions / bare-Bubble handler calls that actually
implement it (there is no single "run this scenario" entry point in the
codebase -- character_brain.py's own docstring says as much: only one
vertical slice, decide_app_focus, is migrated onto a unified pipeline so
far). Where the plan's own wording ("relationship-aware reminder" for
Scenario F) doesn't match anything actually implemented, the test says so
in its docstring instead of asserting something untrue.

Same "construct via __new__, no real Qt widgets" approach as
test_ui_game_reactions.py/test_daily_life_tick_wiring.py."""
from types import SimpleNamespace

from nikki.ai import affection as affection_module, character_brain, goals, needs as needs_module, social_awareness, threads
from nikki.ai.agenda import Agenda
from nikki.ai.character_brain import AgentSignals, decide_next
from nikki.ai.threads import ThreadStore
from nikki.avatar import reactions
from nikki.companion import daily
from nikki.interaction import tts
from nikki.ui import bubble as ui


def _bare_bubble(**overrides):
    b = ui.Bubble.__new__(ui.Bubble)
    b.status = "idle"
    b.mood = "content"
    b._personality = SimpleNamespace(traits=lambda: {}, drag_annoy_factor=lambda: 1.0)
    b._drag_offset = None
    b._is_wandering = False
    b._falling = False
    b._dancing_until = 0.0
    b._last_reaction = {}
    b._bounce_start = None
    b._celebrating_until = 0.0
    b._dying_until = 0.0
    b._last_ambient_speech_at = 0.0
    b._drag_times = []
    b._annoyed_shown = False
    b.worker = SimpleNamespace(
        state=SimpleNamespace(
            muted=False, affection=SimpleNamespace(record=lambda *a, **k: None), threads=ThreadStore(),
            agenda=Agenda(),
        ),
        bus=SimpleNamespace(publish=lambda *a, **k: None),
    )
    for key, value in overrides.items():
        setattr(b, key, value)
    return b


# -- Scenario A: user is coding -------------------------------------------
# Plan: low interruption, subtle observation, occasional personalized comment.


def test_scenario_a_coding_suppresses_chatter_but_allows_an_occasional_comment():
    activity = social_awareness.classify_activity(focus_mode="coding", hour=14)
    assert activity == social_awareness.WORKING
    assert social_awareness.policy_for(activity) == social_awareness.SUPPRESSED
    # Low interruption: idle-quip/fidget chatter backs off entirely.
    assert social_awareness.allows_chatter(focus_mode="coding", hour=14) is False

    # Subtle observation: OBSERVE is eligible specifically (only) while coding.
    signals = goals.GoalSignals(
        hour=14, mood="content", energy=60.0, sleepiness=20.0, curiosity=50.0, playfulness=10.0,
        focus_mode="coding", affection_level="friend", idle_ticks=0, status="idle", dragging=False,
    )
    assert goals.goal_for(goals.OBSERVE).eligible(signals) is True

    # Occasional personalized comment: decide_app_focus still fires while
    # coding (it only blocks on fullscreen, not "coding" -- app-focus
    # commentary is the one exception to "low interruption").
    decision = character_brain.decide_app_focus(
        character_brain.BrainSignals(
            status="idle", dragging=False, focus_mode="coding", app="vscode",
            affection_level="friend", curiosity=80.0, last_reaction_at=0.0, cooldown_s=60.0,
            now=1000.0, roll=0.0,
        )
    )
    assert decision is not None
    assert decision.action == "comment_on_app"


# -- Scenario B: user is idle ----------------------------------------------
# Plan: more exploration, more playful behavior, possible greeting.


def test_scenario_b_idle_raises_exploration_and_play_eligibility():
    active_signals = goals.GoalSignals(
        hour=14, mood="content", energy=70.0, sleepiness=20.0, curiosity=60.0, playfulness=65.0,
        focus_mode="normal", affection_level="friend", idle_ticks=0, status="idle", dragging=False,
    )
    idle_signals = goals.GoalSignals(
        hour=14, mood="content", energy=70.0, sleepiness=20.0, curiosity=60.0, playfulness=65.0,
        focus_mode="normal", affection_level="friend", idle_ticks=15, status="idle", dragging=False,
    )
    # Curiosity/playfulness alone already make EXPLORE/PLAY eligible
    # (they don't require idle_ticks), but GET_ATTENTION -- the
    # "possible greeting" goal, walking over to the cursor -- only turns
    # on once idle_ticks crosses its threshold.
    assert goals.goal_for(goals.EXPLORE).eligible(active_signals) is True
    assert goals.goal_for(goals.PLAY).eligible(active_signals) is True
    assert goals.goal_for(goals.GET_ATTENTION).eligible(active_signals) is False
    assert goals.goal_for(goals.GET_ATTENTION).eligible(idle_signals) is True

    # AWAY (OS-level idle) is the ENGAGED interaction tier -- shorter gaps
    # between unprompted remarks than any "busy" category, not longer.
    activity = social_awareness.classify_activity(focus_mode="normal", hour=14, os_idle=True)
    assert activity == social_awareness.AWAY
    assert social_awareness.quip_interval_multiplier(activity) < 1.0


def test_scenario_b_explore_goal_biases_and_starts_an_immediate_wander():
    wander_calls = []
    b = _bare_bubble(
        _pending_goal_bias=None,
        _start_new_wander=lambda: wander_calls.append(True),
        _try_start_follow=lambda forced_mode=None: wander_calls.append(forced_mode),
        _set_action=lambda *a, **k: None,
        _say_ambient=lambda *a, **k: None,
        _cursor_follow_enabled=True,
        worker=SimpleNamespace(
            context=SimpleNamespace(focus_mode="normal"),
            state=SimpleNamespace(
                needs=SimpleNamespace(
                    snapshot=lambda: {"energy": 70.0, "sleepiness": 20.0, "curiosity": 60.0, "playfulness": 10.0},
                    idle_ticks=0,
                ),
                affection=SimpleNamespace(level="friend"),
                daily_life=SimpleNamespace(current_goal=None, check=lambda signals, **_kwargs: goals.EXPLORE),
                user_controls=SimpleNamespace(autonomous_duration_factor=lambda: 1.0),
            ),
        ),
    )
    b._on_daily_life_tick()
    assert wander_calls == [True]
    assert b._pending_goal_bias == "explore"


# -- Scenario C: user returns -----------------------------------------------
# Plan: wake, greet, relationship-aware response.


def test_scenario_c_returning_wakes_and_greets(monkeypatch):
    spoken = []
    monkeypatch.setattr(tts, "say", lambda text, *a, **k: spoken.append(text))
    b = _bare_bubble()
    # session_watch.py's unlock/wake/OS-idle-return paths all funnel into
    # the same "welcomed_back" event (see ui_reactions.py's
    # _on_session_locked/_on_session_woke/_on_idle_state) -- dispatching it
    # directly exercises exactly what those handlers trigger.
    b._dispatch_reaction("welcomed_back")
    import time as _time

    _time.sleep(0.05)  # spoken on a daemon thread
    assert spoken and spoken[0] in reactions.WELCOME_BACK_LINES
    assert b._bounce_start is not None  # the "jump" animation = the wake/greet flourish


def test_scenario_c_greeting_text_is_relationship_aware():
    """Not implemented in the welcomed_back reaction itself
    (WELCOME_BACK_LINES is a flat, non-tiered pool) -- the actual
    relationship-aware greeting lives in Affection.greeting(), a separate
    code path (used by commands.py's "hello" handling). This test pins
    what "relationship-aware" really means today rather than asserting the
    plan's wording against a path that doesn't vary by tier."""
    stranger = SimpleNamespace(level="stranger")
    best_friend = SimpleNamespace(level="best friend")
    stranger_lines = affection_module._GREETINGS["stranger"]
    best_friend_lines = affection_module._GREETINGS["best friend"]
    assert stranger_lines != best_friend_lines


# -- Scenario D: repeated dragging -------------------------------------------
# Plan: stress increase, grumpy behavior, reduced tolerance.


def test_scenario_d_repeated_dragging_crosses_the_teased_threshold():
    published = []
    b = _bare_bubble()
    b.worker.bus = SimpleNamespace(publish=lambda event, **payload: published.append(event))
    for _ in range(4):  # default threshold: 4 picks-up within the rolling window
        b._react_to_pickup()
    assert published[0] == "drag"
    assert "teased" in published  # crossing the threshold reads as "being teased"
    assert published.count("teased") == 1  # only once per burst, not every pickup past it


def test_scenario_d_stress_increase_and_reduced_tolerance(tmp_path):
    # Stress increase: "teased" costs 3x the stress a single "drag" does.
    assert needs_module.event_delta("teased")["stress"] > needs_module.event_delta("drag")["stress"]

    n = needs_module.Needs(path=tmp_path / "needs.json")
    before = n.snapshot()["stress"]
    n.apply_event("teased")
    after = n.snapshot()["stress"]
    assert after > before  # the literal stress increase

    # Reduced tolerance: a lower drag_annoy_factor (mischievous personality
    # trait) reaches the "teased" threshold at FEWER pick-ups, not more.
    tolerant = _bare_bubble(_personality=SimpleNamespace(traits=lambda: {}, drag_annoy_factor=lambda: 2.0))
    low_tolerance = _bare_bubble(_personality=SimpleNamespace(traits=lambda: {}, drag_annoy_factor=lambda: 0.5))
    tolerant_published, low_tolerance_published = [], []
    tolerant.worker.bus = SimpleNamespace(publish=lambda event, **payload: tolerant_published.append(event))
    low_tolerance.worker.bus = SimpleNamespace(publish=lambda event, **payload: low_tolerance_published.append(event))
    for _ in range(3):
        tolerant._react_to_pickup()
        low_tolerance._react_to_pickup()
    assert "teased" not in tolerant_published  # threshold not reached yet (needs 4*2.0=8)
    assert "teased" in low_tolerance_published  # threshold already crossed (needs 4*0.5=2)


# -- Scenario E: meeting -----------------------------------------------------
# Plan: quiet mode, minimal animation, no unnecessary speech.


def test_scenario_e_meeting_mutes_and_suppresses_chatter(monkeypatch):
    activity = social_awareness.classify_activity(focus_mode="normal", hour=14, meeting_active=True)
    assert activity == social_awareness.MEETING
    assert social_awareness.policy_for(activity) == social_awareness.QUIET
    assert social_awareness.allows_ambient(activity) is False
    assert social_awareness.allows_chatter(focus_mode="normal", hour=14, meeting_active=True) is False

    monkeypatch.setattr(tts, "say", lambda *a, **k: None)
    b = _bare_bubble()
    assert b.worker.state.muted is False
    b._dispatch_reaction("meeting_started")
    assert b.worker.state.muted is True  # quiet mode, the literal consequence of the reaction table's "quiet_mode" action


# -- Scenario F: long work session -------------------------------------------
# Plan: subtle break awareness, no spam. ("relationship-aware reminder" is
# not implemented -- both the break-suggested and long-session lines are
# fixed f-strings, not varied by affection tier; flagged rather than
# asserted against.)


def test_scenario_f_break_suggestion_fires_once_per_interval_not_every_tick():
    published = []
    tracker = daily.SessionTracker(bus=SimpleNamespace(publish=lambda event, **payload: published.append(payload)), interval_min=3)
    fired = [tracker.tick() for _ in range(9)]  # 9 ticks, a 3-tick interval
    # No spam: exactly 3 nudges out of 9 ticks, not one per tick, and each
    # nudge resets the count instead of re-firing on every subsequent tick.
    assert fired.count(True) == 3
    assert len(published) == 3


def test_scenario_f_break_suggested_waits_out_a_conversation():
    """M2: the nudge is proposed to the agenda; the brain holds it while
    Nikki is mid-conversation (never interrupts) and says it -- with its
    yes/no question -- once she's free, instead of dropping it."""
    import time as _time

    b = _bare_bubble()
    b.status = "speaking"
    b._on_break_suggested(minutes=180)
    pending = b.worker.state.agenda.pending()
    assert len(pending) == 1

    def signals(tier_ok):
        return AgentSignals(
            now=_time.time(), tier_ok=tier_ok, away=False, idle=False, in_meeting=False,
            focus_mode="normal", since_unprompted_s=10_000.0,
        )

    delivery, held = decide_next(signals(tier_ok=False), pending)
    assert delivery is None and set(held.values()) == {"busy"}  # never interrupts a conversation

    delivery, _ = decide_next(signals(tier_ok=True), pending)
    assert "3.0 hours" in delivery.text
    assert delivery.thread == (threads.BREAK_OFFER, {})  # opened as it's said; a yes takes the break

"""Unit tests for the unified emotion pipeline's pure pieces:
nikki/ai/emotion_engine.py (the one source of truth for mood),
nikki/ai/social_cues.py (what an utterance means socially),
character_brain's emotion -> gesture decisions, the cursor-play detector,
and performance.mouth_open (lip-sync timing). The end-to-end flows that
connect them live in test_unified_behaviour.py."""
import pytest

from nikki.ai import character_brain, emotion_rules, moods, social_cues
from nikki.ai.emotion_engine import SETTLE, EmotionContext, EmotionEngine, semantic_event
from nikki.avatar import performance
from nikki.core import debug_log, state_machine
from nikki.perception.cursor_play import CursorPlayDetector


def _engine(**ctx):
    changes = []
    engine = EmotionEngine(context_fn=lambda: EmotionContext(**ctx), clock=lambda: 0.0)
    engine.add_listener(lambda old, new: changes.append((old.mood, new.mood, new.cause)))
    engine.set_baseline("content", reason="startup", now=0.0)
    return engine, changes


# -- the rule table ------------------------------------------------------------

def test_every_reaction_is_a_real_mood_with_a_sane_shape():
    for event, rule in emotion_rules.EMOTION_RULES.items():
        if rule.reaction is None:
            continue
        assert rule.reaction in moods.MOODS, event
        assert 0.0 < rule.intensity <= 1.0, event
        assert rule.hold_s > 0.0, event


def test_settle_moods_are_real_moods():
    for start, end in SETTLE.items():
        assert start in moods.MOODS and end in moods.MOODS


# -- reactions: immediate, layered over the baseline ---------------------------

def test_a_caused_reaction_shows_immediately_over_the_baseline():
    engine, changes = _engine()
    state = engine.feel("user_praised", now=10.0)
    assert state.mood == engine.mood == "proud"
    assert state.cause == "user_praised" and state.reason == "you complimented her"
    assert state.baseline == "content" and state.previous == "content"
    assert changes[-1] == ("content", "proud", "user_praised")


def test_an_event_without_a_reaction_only_tilts_the_drift():
    engine, changes = _engine()
    assert engine.feel("app_focused", now=1.0) is None
    assert engine.mood == "content"
    assert engine.bias.bias_weights(now=1.0)["curious"] > 0.0


def test_drift_waits_under_a_live_reaction():
    engine, _ = _engine()
    engine.feel("user_praised", now=0.0)
    assert engine.set_baseline("sleepy", now=5.0) is False
    assert engine.mood == "proud" and engine.state.baseline == "sleepy"


def test_a_weaker_reaction_cannot_stomp_a_stronger_one():
    engine, changes = _engine()
    engine.feel("game_win", now=0.0)  # excited 0.7
    assert engine.feel("user_interrupted", now=1.0) is None  # curious 0.45
    assert engine.mood == "excited"
    assert debug_log.recent_events(1)[0]["kind"] == "suppressed"


def test_a_cue_too_weak_to_change_the_feeling_is_still_acknowledged():
    engine, _ = _engine(affection_level="stranger")  # a stranger's hello is milder than a win
    heard = []
    engine.add_listener(lambda old, new: heard.append(new))
    engine.feel("game_win", now=0.0)
    engine.feel("user_greeted", now=1.0)
    ack = heard[-1]
    assert ack.acknowledged and ack.cause == "user_greeted" and ack.mood == "excited"
    assert engine.state.cause == "game_win" and not engine.state.acknowledged  # the state itself is unchanged


def test_the_same_feeling_again_refreshes_instead_of_restarting():
    engine, _ = _engine()
    first = engine.feel("petted", now=0.0)
    again = engine.feel("chase_start", now=50.0)  # playful, a different mood
    assert again.mood == "playful"
    third = engine.express("playful", 0.4, cause="conversation", reason="r", hold_s=10.0, now=60.0)
    assert third.until >= again.until  # the longer hold is kept
    assert first.mood == "happy"


def test_intensity_decays_over_the_hold():
    engine, _ = _engine()
    engine.feel("user_praised", now=0.0)
    full = engine.intensity(now=0.0)
    late = engine.intensity(now=200.0)
    assert late < full
    assert late > 0.0


def test_a_strong_reaction_settles_through_a_softer_mood_then_returns_to_baseline():
    engine, changes = _engine(affection_level="stranger")  # no banter: a stranger's tease annoys her
    engine.set_baseline("happy", now=0.0)
    hold = emotion_rules.rule_for("teased").hold_s
    engine.feel("teased", now=0.0)
    assert engine.mood == "grumpy"
    assert engine.tick(now=hold - 1) is False
    assert engine.tick(now=hold + 1) is True
    assert engine.mood == "content" and engine.state.settling  # grumpy -> content, not straight to cheerful
    engine.tick(now=hold + 200)
    assert engine.mood == "happy" and not engine.state.reacting


def test_settling_is_skipped_when_the_baseline_is_already_the_softer_mood():
    engine, _ = _engine(affection_level="stranger")  # baseline content == grumpy's settle mood
    engine.feel("teased", now=0.0)
    engine.tick(now=1000.0)
    assert engine.mood == "content" and not engine.state.reacting


def test_cooldown_ignores_a_burst_of_the_same_event():
    engine, changes = _engine()
    engine.feel("double_click", now=0.0)
    count = len(changes)
    assert engine.feel("double_click", now=1.0) is None
    assert len(changes) == count


def test_listeners_and_the_log_see_every_transition():
    engine, changes = _engine()
    engine.feel("user_thanked", now=0.0)
    entry = debug_log.recent_events(1)[0]
    assert entry["category"] == "emotion" and entry["kind"] == "reaction"
    assert entry["event"] == "user_thanked" and entry["new"] == "grateful"


def test_a_broken_listener_or_context_never_stops_a_feeling():
    def broken():
        raise RuntimeError("store unavailable")

    engine = EmotionEngine(context_fn=broken, clock=lambda: 0.0)
    engine.add_listener(lambda old, new: 1 / 0)
    engine.set_baseline("content", now=0.0)
    assert engine.feel("user_thanked", now=0.0).mood == "grateful"


# -- context shapes the reaction -------------------------------------------------

def test_a_hello_after_a_long_absence_is_excited():
    engine, _ = _engine(absence_s=7200.0)
    assert engine.feel("user_greeted", now=0.0).mood == "excited"


def test_back_from_a_coffee_is_a_smaller_welcome():
    short, _ = _engine(absence_s=120.0)
    long, _ = _engine(absence_s=7200.0)
    assert short.feel("welcomed_back", now=0.0).peak < long.feel("welcomed_back", now=0.0).peak


def test_a_friends_first_tease_is_banter_then_it_annoys_her():
    engine, _ = _engine(affection_level="best friend")
    assert engine.feel("user_teased", now=0.0).mood == "playful"
    assert engine.feel("user_teased", now=60.0).mood == "grumpy"


def test_a_strangers_tease_is_just_annoying():
    engine, _ = _engine(affection_level="stranger")
    assert engine.feel("user_teased", now=0.0).mood == "grumpy"


def test_good_night_at_bedtime_is_sleepy_but_mid_afternoon_is_a_goodbye():
    night, _ = _engine(hour=23)
    afternoon, _ = _engine(hour=15)
    assert night.feel("user_said_goodnight", now=0.0).mood == "sleepy"
    assert afternoon.feel("user_said_goodnight", now=0.0).mood == "content"


def test_closeness_and_personality_scale_intensity():
    stranger, _ = _engine(affection_level="stranger")
    best, _ = _engine(affection_level="best friend")
    shy, _ = _engine(affection_level="best friend", traits={"shy": 1.0})
    best_peak = best.feel("user_thanked", now=0.0).peak
    assert stranger.feel("user_thanked", now=0.0).peak < best_peak
    assert shy.feel("user_thanked", now=0.0).peak < best_peak


def test_presence_edges_map_to_the_user_leaving():
    assert semantic_event("idle_state", {"idle": True}) == "user_left"
    assert semantic_event("idle_state", {"idle": False}) is None
    assert semantic_event("session_locked", {"locked": True}) == "user_left"
    engine, _ = _engine()
    assert engine.feel("idle_state", now=0.0, idle=True).mood == "sleepy"


# -- social cues -------------------------------------------------------------------

@pytest.mark.parametrize(
    "text,cue",
    [
        ("hello", "user_greeted"),
        ("Hi Nikki!", "user_greeted"),
        ("hey there, how are you", "user_greeted"),
        ("good morning", "user_greeted"),
        ("hey can you open spotify", None),
        ("thanks!", "user_thanked"),
        ("no thanks", None),
        ("you're amazing", "user_praised"),
        ("you are the best", "user_praised"),
        ("you are so dumb", "user_teased"),
        ("can you help me with this", "user_asked_help"),
        ("I finally finished my essay", "user_accomplished"),
        ("thank you, I passed!", "user_accomplished"),
        ("good night", "user_said_goodnight"),
        ("thanks, good night", "user_said_goodnight"),
        ("I had a good night", None),
        ("see you tomorrow", "user_said_goodbye"),
        ("open youtube", None),
        ("", None),
        (None, None),
    ],
)
def test_social_cues(text, cue):
    assert social_cues.classify(text) == cue


def test_every_cue_has_an_emotion_rule():
    for cue, _pattern in social_cues._CUES:
        assert emotion_rules.rule_for(cue) is not None, cue


# -- the brain: feeling -> gesture ------------------------------------------------------

def _signals(cause, mood, tier=state_machine.IDLE, level="friend", last=None, now=100.0, settling=False):
    return character_brain.EmotionSignals(
        cause=cause, mood=mood, intensity=0.7, current_tier=tier, affection_level=level,
        now=now, last_gesture_at=last or {}, settling=settling,
    )


def test_every_gesture_rule_targets_a_known_cause():
    known = set(emotion_rules.EMOTION_RULES)
    for cause, _mood in character_brain.EMOTIONAL_BEHAVIOURS:
        assert cause in known, cause


def test_mood_narrows_the_gesture():
    playful = character_brain.decide_emotional_response(_signals("user_teased", "playful"))
    grumpy = character_brain.decide_emotional_response(_signals("user_teased", "grumpy"))
    assert playful.animation_hint == "tease" and grumpy.animation_hint == "huff"


def test_strangers_get_a_wave_and_friends_get_familiar_variety():
    stranger = character_brain.decide_emotional_response(_signals("user_greeted", "happy", level="stranger", last={"wave": 0.0}))
    friend = character_brain.decide_emotional_response(_signals("user_greeted", "happy", level="friend", last={"wave": 90.0}))
    assert stranger.animation_hint == "wave"
    assert friend.animation_hint == "hop"  # the familiar variant, since the wave was just used


def test_a_flourish_is_not_repeated_back_to_back():
    assert character_brain.decide_emotional_response(_signals("user_thanked", "grateful", last={"thank_you": 90.0})) is None
    assert character_brain.decide_emotional_response(_signals("user_thanked", "grateful", last={"thank_you": 0.0})) is not None


def test_functional_gestures_always_play():
    assert character_brain.decide_emotional_response(_signals("user_asked_help", "curious", last={"attend": 99.0})) is not None


def test_settling_and_baseline_changes_never_gesture():
    assert character_brain.decide_emotional_response(_signals("user_praised", "happy", settling=True)) is None
    assert character_brain.decide_emotional_response(_signals(None, "happy")) is None


def test_a_gesture_respects_the_priority_tiers():
    # mid-conversation: a conversation gesture plays, an ambient one waits
    assert character_brain.decide_emotional_response(_signals("user_greeted", "happy", tier=state_machine.CONVERSATION))
    assert character_brain.decide_emotional_response(_signals("ignored", "grumpy", tier=state_machine.CONVERSATION)) is None
    # a scripted flourish (celebration) is never interrupted
    assert character_brain.decide_emotional_response(_signals("user_greeted", "happy", tier=state_machine.REACTING)) is None


def _check(**overrides):
    base = dict(now=10_000.0, idle=True, away=False, tier_ok=True, idle_since=0.0, last_check_at=0.0, unanswered=0)
    base.update(overrides)
    return character_brain.CheckSignals(**base)


def test_checking_on_you_backs_off_and_stops():
    assert character_brain.decide_check_on_user(_check()) is not None
    # each unanswered check doubles the wait
    assert character_brain.decide_check_on_user(_check(last_check_at=9_000.0, unanswered=1)) is None
    assert character_brain.decide_check_on_user(_check(now=20_000.0, last_check_at=18_000.0, unanswered=1)) is not None
    # three unanswered: stops until you're back
    assert character_brain.decide_check_on_user(_check(now=1e9, unanswered=3)) is None


def test_no_check_when_you_are_clearly_gone_or_she_is_busy():
    assert character_brain.decide_check_on_user(_check(away=True)) is None
    assert character_brain.decide_check_on_user(_check(idle=False)) is None
    assert character_brain.decide_check_on_user(_check(tier_ok=False)) is None


# -- cursor play -------------------------------------------------------------------------

def test_waving_the_cursor_around_her_is_play():
    detector = CursorPlayDetector()
    fired = [detector.feed(i * 0.1, 500 + (60 if i % 2 else -60), 500, near=True) for i in range(20)]
    assert fired.count(True) == 1


def test_a_parked_or_passing_cursor_is_not_play():
    parked = CursorPlayDetector()
    assert not any(parked.feed(i * 0.1, 500, 500, near=True) for i in range(30))
    passing = CursorPlayDetector()
    assert not any(passing.feed(i * 0.1, 500 + i * 80, 500, near=i < 5) for i in range(20))


# -- lip sync ------------------------------------------------------------------------------

def test_the_mouth_moves_with_the_words_and_closes_between_them():
    perf = performance.build_performance("Hello there friend", 1.5, mood="happy")
    samples = [performance.mouth_open(perf, t / 100) for t in range(150)]
    assert any(samples) and not all(samples)
    first = perf.words[0]
    assert performance.mouth_open(perf, first.start_s) is False  # closed at the word edge
    assert performance.mouth_open(perf, -0.1) is False and performance.mouth_open(perf, 1.5) is False

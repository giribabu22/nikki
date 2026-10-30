"""Phase 6: the affection tiers actually gate content now -- unlocked_for()
booleans at every tier boundary, Best-Friend-only nicknames, and the
Friend+ habit-line variants. Scoring/decay of Affection itself is untouched
(covered by test_affection.py)."""
from nikki.ai.affection import Affection, _NICKNAMES
from nikki.ai.memory import habit_line

# (score, tier, expected) -- every boundary floor/ceiling from _LEVELS
_TIER_BOUNDARIES = [
    (0.0, "stranger", True),
    (19.0, "acquaintance", False),
    (20.0, "acquaintance", True),
    (39.0, "friend", False),
    (40.0, "friend", True),
    (59.0, "close friend", False),
    (60.0, "close friend", True),
    (79.0, "best friend", False),
    (80.0, "best friend", True),
    (100.0, "best friend", True),
]


def _affection_at(score: float) -> Affection:
    a = Affection.__new__(Affection)  # skip file IO
    a.score = score
    return a


def test_unlocked_for_unknown_tier_is_false():
    a = _affection_at(100.0)
    assert a.unlocked_for("godparent") is False


def test_unlocked_for_boundaries():
    for score, tier, expected in _TIER_BOUNDARIES:
        a = _affection_at(score)
        assert a.unlocked_for(tier) is expected, f"score={score} tier={tier}"


def test_unlocked_for_higher_tier_implies_lower():
    """Once a tier is unlocked, every tier below it is too (no gaps)."""
    a = _affection_at(60.0)  # close friend
    assert a.unlocked_for("best friend") is False
    assert a.unlocked_for("close friend") is True
    assert a.unlocked_for("friend") is True
    assert a.unlocked_for("acquaintance") is True
    assert a.unlocked_for("stranger") is True


def test_nickname_none_below_best_friend():
    for score in (0.0, 19.0, 20.0, 39.0, 40.0, 59.0, 60.0, 79.0):
        assert _affection_at(score).nickname() is None, f"score={score}"


def test_nickname_only_at_best_friend():
    for score in (80.0, 90.0, 100.0):
        assert _affection_at(score).nickname() in _NICKNAMES, f"score={score}"


def test_nickname_always_a_valid_choice():
    # Repeated calls at the same best-friend score all come from the list
    # (the choice itself is random, but it must always be a valid nickname).
    a = _affection_at(95.0)
    assert a.nickname() in _NICKNAMES
    assert a.nickname() in _NICKNAMES


def test_greeting_is_tier_aware():
    """greeting() picks from the tier's own line pool (the levels table
    drives both level name and greeting set, so they can't drift apart)."""
    from nikki.ai.affection import _GREETINGS

    for score, tier in [(5.0, "stranger"), (30.0, "acquaintance"), (50.0, "friend"),
                        (70.0, "close friend"), (90.0, "best friend")]:
        assert _affection_at(score).greeting() in _GREETINGS[tier], f"score={score}"


# -- habit lines -----------------------------------------------------------

def test_habit_line_friend_variants():
    assert habit_line("game_win", "", friend=False) == "Winning time!"
    assert habit_line("game_win", "", friend=True) == "Winning time, buddy!"
    assert habit_line("tap", "", friend=False) == "Tap time!"
    assert habit_line("tap", "", friend=True) == "Hello again, friend!"


def test_habit_line_app_focus_ignores_friend_flag():
    """App-habit lines come from the Phase 4 reaction table for both tiers --
    the friend flag only warms up the generic templates, not the seeded app
    reactions (those are already friendly). reaction_for() picks randomly, so
    assert membership in the vs-code line pool rather than equality (that
    would compare two independent random draws and flake)."""
    from nikki.ai.context import APP_REACTIONS

    vs_code_lines = [line for kws, lines in APP_REACTIONS if "vs code" in kws for line in lines]
    assert vs_code_lines
    assert habit_line("app_focused", "vs code", friend=True) in vs_code_lines
    assert habit_line("app_focused", "vs code", friend=False) in vs_code_lines


def test_habit_line_unknown_event_ignores_friend_flag():
    assert habit_line("mystery", "x", friend=True) == "Looks like x time!"

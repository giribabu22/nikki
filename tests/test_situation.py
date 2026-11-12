"""P3.2: the situation model from seeded journal entries."""
from nikki.ai.session_journal import JournalEntry
from nikki.mind import beliefs, situation
from nikki.mind.beliefs import BeliefStore

T0 = 1_000_000.0


def _ctx(min_, app, project=None):
    data = {"app": app, **({"project": project} if project else {})}
    return JournalEntry(T0 + min_ * 60, "context", f"focused {app}", data)


def _build(min_, ok=False):
    return JournalEntry(T0 + min_ * 60, "event", "build passed" if ok else "build failed", {})


def _now(min_):
    return T0 + min_ * 60


def test_brief_example_code_errors_and_bouncing(tmp_path):
    store = BeliefStore(tmp_path / "b.jsonl")
    entries = [
        _ctx(0, "vs code", "nikki"), _build(5), _ctx(8, "terminal"), _ctx(10, "chrome"),
        _build(12), _ctx(14, "vs code", "nikki"), _ctx(16, "chrome"), _build(18),
        _ctx(20, "vs code", "nikki"), _ctx(22, "chrome"), _ctx(24, "vs code", "nikki"),
    ]
    s = situation.assess(entries, _now(26), beliefs=store)
    assert s.project == "nikki" and s.app == "vs code"
    assert s.stuck and any("build failed 3 times" in x for x in s.stuck_signals)
    assert any("back and forth" in x for x in s.stuck_signals)
    assert s.guess.status == beliefs.INFERRED and "problems on nikki" in s.guess.claim
    assert 0.5 < s.guess.confidence <= 0.9 and s.guess.evidence
    assert s.confirmed == ()


def test_observed_inferred_confirmed_are_kept_apart(tmp_path):
    store = BeliefStore(tmp_path / "b.jsonl")
    entries = [_ctx(0, "vs code", "nikki")]
    first = situation.assess(entries, _now(50), beliefs=store)
    store.confirm(first.guess.id)
    again = situation.assess(entries, _now(51), beliefs=store)
    assert [b.claim for b in again.confirmed] == ["working on nikki"]
    text = situation.describe(again)
    assert text.startswith("I can see vs code on nikki")
    assert "that's a guess" in text and "You told me working on nikki." in text


def test_no_project_means_no_guess_and_never_pretends():
    s = situation.assess([_ctx(0, "chrome")], _now(30))
    assert s.guess is None and s.project is None
    assert "enough" not in situation.describe(s)  # it still reports what it can see
    empty = situation.assess([], _now(30))
    assert empty.focus_state == "unknown"
    assert "don't have enough" in situation.describe(empty)


def test_focus_states():
    deep = situation.assess([_ctx(0, "vs code", "nikki")], _now(40))
    assert deep.focus_state == "deep"
    brief = situation.assess([_ctx(0, "vs code", "nikki")], _now(10))
    assert brief.focus_state == "focused"
    apps = ["vs code", "chrome", "terminal", "chrome", "vs code", "chrome"]
    hop = situation.assess([_ctx(i * 2, a) for i, a in enumerate(apps)], _now(12))
    assert hop.focus_state == "switching"
    assert situation.assess([_ctx(0, "vs code")], _now(40), away=True).focus_state == "away"
    assert situation.assess([_ctx(0, "vs code")], _now(40), idle=True).focus_state == "idle"


def test_passing_build_clears_the_stuck_signal():
    entries = [_ctx(0, "vs code", "nikki"), _build(2), _build(4), _build(6), _build(8, ok=True)]
    assert not situation.assess(entries, _now(10)).stuck


def test_rejected_guess_is_not_offered_again(tmp_path):
    store = BeliefStore(tmp_path / "b.jsonl")
    entries = [_ctx(0, "vs code", "nikki")]
    first = situation.assess(entries, _now(30), beliefs=store)
    store.retire(first.guess.id)
    assert situation.assess(entries, _now(31), beliefs=store).guess is None


def test_low_confidence_guess_is_not_spoken():
    s = situation.assess([_ctx(0, "vs code", "nikki")], _now(6))
    assert s.guess is not None and s.guess.confidence < beliefs.SPEAK_FLOOR
    assert "guess" not in situation.describe(s)


def test_project_names_keep_their_capitals_when_spoken(tmp_path):
    store = BeliefStore(tmp_path / "b.jsonl")
    s = situation.assess([_ctx(0, "vs code", "Nexus")], _now(40), beliefs=store)
    assert "working on Nexus" in situation.describe(s) and "nexus" not in situation.describe(s)
    assert beliefs.sentence_case("it looks like you're on Nexus") == "It looks like you're on Nexus"
    assert beliefs.sentence_case("") == ""

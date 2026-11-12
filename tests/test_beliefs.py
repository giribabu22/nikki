"""P3.1: observed / inferred / confirmed beliefs and their rules."""
from nikki.mind import beliefs
from nikki.mind.beliefs import BeliefStore


def test_infer_creates_inferred_and_refreshes_instead_of_duplicating(tmp_path):
    store = BeliefStore(tmp_path / "b.jsonl")
    a = store.infer("project:nikki", "working on nikki", 0.5, ["20 min in vs code"])
    b = store.infer("project:nikki", "working on nikki", 0.8, ["45 min in vs code"])
    assert a.id == b.id and a.status == beliefs.INFERRED
    assert len(store.active()) == 1 and store.active()[0].confidence == 0.8


def test_only_confirm_makes_a_belief_confirmed(tmp_path):
    store = BeliefStore(tmp_path / "b.jsonl")
    b = store.infer("project:nikki", "working on nikki", 0.99)
    assert b.status == beliefs.INFERRED  # even at 0.99
    assert store.confirmed() == []
    store.confirm(b.id)
    assert [x.claim for x in store.confirmed()] == ["working on nikki"]
    # a stored "confirmed" status that nobody confirmed is demoted on load
    (tmp_path / "evil.jsonl").write_text(
        '{"subject": "s", "claim": "c", "status": "observed", "confidence": 1}\n', encoding="utf-8"
    )
    assert BeliefStore(tmp_path / "evil.jsonl").confirmed() == []


def test_rejected_inference_is_never_guessed_again(tmp_path):
    store = BeliefStore(tmp_path / "b.jsonl")
    b = store.infer("project:nikki", "working on nikki", 0.7)
    store.retire(b.id)
    assert store.infer("project:nikki", "working on nikki", 0.95) is None
    assert store.active() == []


def test_ask_candidate_needs_confidence_and_cooldown(tmp_path):
    store = BeliefStore(tmp_path / "b.jsonl")
    weak = store.infer("a", "weak", 0.4)
    strong = store.infer("b", "strong", 0.7)
    assert store.ask_candidate(now=1000.0).id == strong.id
    store.mark_asked(strong.id, now=1000.0)
    assert store.ask_candidate(now=1000.0 + 3600) is None  # asked within a day; weak is below the floor
    assert store.ask_candidate(now=1000.0 + 25 * 3600).id == strong.id
    assert weak.confidence < beliefs.ASK_FLOOR


def test_phrase_hedges_inferences_and_states_confirmed_facts(tmp_path):
    store = BeliefStore(tmp_path / "b.jsonl")
    b = store.infer("p", "working on nikki", 0.6)
    assert beliefs.phrase(b).startswith("my guess is you're")
    b.confidence = 0.8
    assert beliefs.phrase(b).startswith("it looks like you're")
    store.confirm(b.id)
    assert beliefs.phrase(b) == "working on nikki"


def test_persists_and_forgets(tmp_path):
    path = tmp_path / "b.jsonl"
    BeliefStore(path).infer("p", "c", 0.7)
    store = BeliefStore(path)
    assert len(store.active()) == 1
    assert store.forget_all() == 1 and BeliefStore(path).active() == []

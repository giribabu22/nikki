import json

import pytest

from nikki.automation import conversation_benchmark as cb


@pytest.fixture(scope="module")
def dialogues():
    return cb.load_dialogues()


def test_the_unseen_set_is_well_formed(dialogues):
    assert cb.validate(dialogues) == []
    assert {d["category"] for d in dialogues} == set(cb.CATEGORIES)
    assert {d["split"] for d in dialogues} == set(cb.SPLITS)


def test_templates_never_straddle_splits(dialogues):
    splits = {}
    for d in dialogues:
        splits.setdefault(d["template"], set()).add(d["split"])
    assert all(len(s) == 1 for s in splits.values())


def test_no_turn_copies_or_closely_paraphrases_a_frozen_case(dialogues):
    assert cb.leakage(dialogues, cb.frozen_corpus(), threshold=0.7) == []


def test_no_turn_repeats_a_test_suite_phrase(dialogues):
    assert cb.leakage(dialogues, {"tests": cb.test_corpus()}, threshold=1.0) == []


def test_the_unseen_set_matches_its_frozen_hash():
    manifest = json.loads(cb.FROZEN_MANIFEST.read_text(encoding="utf-8"))
    rel = "tests/fixtures/conversation_benchmark/unseen_v1.jsonl"
    assert manifest["files"][rel] == cb.file_sha256(cb.ROOT / rel)


def _result(turn, **kw):
    r = cb.TurnResult(dialogue="d", category="desktop", split="dev", index=0, said=turn["u"],
                      expect=sorted(cb.expected_set(turn["expect"])))
    for k, v in kw.items():
        setattr(r, k, v)
    return cb.score_turn(r, turn)


def test_an_action_on_a_chat_turn_is_a_false_action_not_just_a_miss():
    r = _result({"u": "i love music", "expect": "chat"}, acted=["PLAY_MUSIC"])
    assert not r.route_ok and r.false_action


def test_asking_on_a_chat_turn_is_counted_apart_from_false_actions():
    r = _result({"u": "i need to wake up early", "expect": "chat"}, asked=["REMIND_ONESHOT"])
    assert not r.route_ok and not r.false_action and r.asked_on_chat


def test_clarify_passes_on_a_question_and_fails_on_an_action():
    assert _result({"u": "open it", "expect": "clarify"}, replies=["Open what?"]).route_ok
    assert _result({"u": "open it", "expect": "clarify"}, asked=["OPEN_APP"]).route_ok
    r = _result({"u": "open it", "expect": "clarify"}, acted=["OPEN_APP"])
    assert not r.route_ok and r.false_action


def test_ability_selection_needs_the_right_intent_and_argument():
    turn = {"u": "open excel", "expect": ["OPEN_APP"], "args_any": ["excel"]}
    assert _result(turn, acted=["OPEN_APP"], args_text="excel").args_ok
    assert _result(turn, acted=["OPEN_APP"], args_text="word").args_ok is False


def test_reply_keywords_are_checked_only_when_nikki_talks():
    turn = {"u": "which city", "expect": "chat", "reply_any": ["pune"]}
    assert _result(turn, replies=["She is moving to Pune."]).reply_ok
    assert _result(turn, replies=["Somewhere nice."]).reply_ok is False


def test_steps_must_come_in_order():
    turn = {"u": "x", "expect": ["SYSTEM_VOLUME_DOWN", "OPEN_APP"], "steps": [["SYSTEM_VOLUME_DOWN"], ["OPEN_APP"]]}
    assert _result(turn, acted=["SYSTEM_VOLUME_DOWN", "OPEN_APP"]).steps_ok
    assert not _result(turn, acted=["OPEN_APP", "SYSTEM_VOLUME_DOWN"]).steps_ok


def test_agent_task_entries_count_as_their_intent():
    r = _result({"u": "find flights", "expect": ["AGENT_TASK"]}, acted=["AGENT_TASK: find flights"])
    assert r.route_ok


def test_summary_keeps_false_actions_out_of_intent_accuracy():
    turns = {("a", 0): {"u": "play jazz", "expect": ["PLAY_MUSIC"]}, ("b", 0): {"u": "i like jazz", "expect": "chat"}}
    a = _result(turns[("a", 0)], acted=["PLAY_MUSIC"])
    a.dialogue = "a"
    b = _result(turns[("b", 0)], acted=["PLAY_MUSIC"])
    b.dialogue = "b"
    s = cb.summarize([a, b], turns)
    assert s["intent_accuracy"] == {"ok": 1, "n": 1, "pct": 100.0}
    assert s["false_actions"]["count"] == 1 and s["false_actions"]["n"] == 1
    assert s["chat_vs_action"]["ok"] == 1

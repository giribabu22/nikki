"""Upgrade 5, games. Live logs: "can you play Rock paper scissor" wasn't
recognized, so the AI model narrated a pretend game ("You won! You played
rock..."); the camera version read a resting open hand as "paper" the
instant it asked; an unseen hand was declared a tie."""
import random

from nikki.companion import games


class _Rng(random.Random):
    def __init__(self, picks):
        super().__init__(0)
        self.picks = list(picks)

    def choice(self, seq):
        return self.picks.pop(0)


def _play(captures, heard=(), picks=("scissors", "scissors", "scissors", "scissors", "scissors")):
    said = []
    heard = list(heard)
    if captures is None:
        capture = None
    else:
        captures = list(captures)
        capture = lambda: captures.pop(0) if captures else None  # noqa: E731
    won = games.rock_paper_scissors_match(capture, lambda: heard.pop(0) if heard else None, said.append, rng=_Rng(picks))
    return won, said


def test_counts_down_before_reading_your_hand():
    order = []
    said = []

    def capture():
        order.append(("look", said[-1]))
        return "rock"

    games.rock_paper_scissors_match(capture, lambda: None, said.append, rng=_Rng(["scissors"] * 5))
    assert order[0][1] == "Rock, paper, scissors... shoot!"  # never before the countdown


def test_best_of_three_with_the_score():
    won, said = _play(["rock", "rock"])
    assert won is True
    assert "Your rock beats my scissors! That's 1 to 0." in said
    assert said[-1].startswith("You win the match, 2 to 0")


def test_an_unseen_hand_can_be_said_instead():
    won, said = _play([None, None], heard=["paper", "stone"], picks=["rock", "scissors"])
    assert any("Just say it" in line for line in said)
    assert "Your paper beats my rock! That's 1 to 0." in said
    assert "Your rock beats my scissors! That's 2 to 0." in said


def test_without_a_camera_she_just_asks():
    won, said = _play(None, heard=["rock", "rock"])
    assert won is True
    assert "Rock, paper, or scissors?" in said


def test_a_missed_round_is_replayed_not_called_a_tie():
    won, said = _play([None, "rock", "rock"], heard=[""])
    assert "I missed that one, let's go again." in said
    assert won is True


def test_spoken_moves_including_stone_and_scissor():
    assert games.parse_rps_move("I'll go with stone") == "rock"
    assert games.parse_rps_move("scissor!") == "scissors"
    assert games.parse_rps_move("hmm") is None


def test_the_model_is_told_not_to_act_out_games():
    from nikki.ai import llm

    assert "Never act out something you aren't actually doing" in llm._SYSTEM_PROMPT

"""Tests for nikki/games.py -- voice mini-games (pure logic, fake I/O)."""
import random

from nikki.companion import games


class Scripted:
    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = 0

    def __call__(self):
        if self.calls < len(self.replies):
            reply = self.replies[self.calls]
            self.calls += 1
            return reply
        return None


class FixedRng:
    """RNG stub so the games are fully deterministic in tests."""

    def __init__(self, number=7, choice="scissors"):
        self.number = number
        self.choice_value = choice

    def randint(self, _a, _b):
        return self.number

    def choice(self, seq):
        return self.choice_value


def test_parse_number_words_and_digits():
    assert games.parse_number("seven") == 7
    assert games.parse_number("the number is 3") == 3
    assert games.parse_number("I pick 9!") == 9
    assert games.parse_number("ten") == 10
    assert games.parse_number("no idea") is None
    assert games.parse_number(None) is None
    assert games.parse_number("") is None
    assert games.parse_number("twenty") is None  # out of the 1-10 range words


def test_guess_the_number_first_guess_win():
    said = []
    won = games.guess_the_number(Scripted(["7"]), said.append, rng=FixedRng(number=7))
    assert won is True
    assert any("Yes" in s or "got it" in s for s in said)


def test_guess_the_number_hint_flow():
    said = []
    # Target is 7; first guess "1" gets a "Higher." hint, then "7" wins.
    won = games.guess_the_number(Scripted(["1", "7"]), said.append, rng=FixedRng(number=7))
    assert won is True
    assert any("Higher." in s for s in said)
    assert not any("Lower." in s for s in said)


def test_guess_the_number_never_hears():
    said = []
    won = games.guess_the_number(Scripted([None, None, None]), said.append, rng=FixedRng(number=7))
    assert won is False
    assert any("didn't catch" in s for s in said)


def test_rock_paper_scissors_player_wins():
    said = []
    # Player says rock; pet always plays scissors; rock beats scissors.
    won = games.rock_paper_scissors(Scripted(["rock"]), said.append, rng=FixedRng(choice="scissors"))
    assert won is True
    assert any("I play scissors" in s for s in said)
    assert any("rock beats scissors" in s for s in said)


def test_rock_paper_scissors_pet_wins():
    said = []
    won = games.rock_paper_scissors(Scripted(["rock"]), said.append, rng=FixedRng(choice="paper"))
    assert won is False
    assert any("paper beats rock" in s for s in said)


def test_rock_paper_scissors_tie():
    said = []
    won = games.rock_paper_scissors(Scripted(["rock"]), said.append, rng=FixedRng(choice="rock"))
    assert won is False
    assert any("Tie" in s for s in said)


def test_rock_paper_scissors_gives_up_after_missed_moves():
    said = []
    won = games.rock_paper_scissors(Scripted(["um", "hmm", "pass"]), said.append, rng=FixedRng(choice="rock"))
    assert won is False
    assert any("tie" in s for s in said)


# -- camera-based Rock Paper Scissors (nikki/vision_games.read_gesture) ----


def test_rock_paper_scissors_camera_player_wins():
    said = []
    won = games.rock_paper_scissors_camera(lambda: "rock", said.append, rng=FixedRng(choice="scissors"))
    assert won is True
    assert any("I see rock" in s for s in said)
    assert any("rock beats scissors" in s for s in said)


def test_rock_paper_scissors_camera_pet_wins():
    said = []
    won = games.rock_paper_scissors_camera(lambda: "rock", said.append, rng=FixedRng(choice="paper"))
    assert won is False
    assert any("paper beats rock" in s for s in said)


def test_rock_paper_scissors_camera_tie():
    said = []
    won = games.rock_paper_scissors_camera(lambda: "rock", said.append, rng=FixedRng(choice="rock"))
    assert won is False
    assert any("Tie" in s for s in said)


def test_rock_paper_scissors_camera_no_clear_read_is_a_tie():
    said = []
    won = games.rock_paper_scissors_camera(lambda: None, said.append, rng=FixedRng(choice="rock"))
    assert won is False
    assert any("couldn't get a clear look" in s for s in said)


def test_rock_paper_scissors_camera_unrecognized_shape_is_a_tie():
    # e.g. classify_hand() returned "gun" -- not a valid RPS move.
    said = []
    won = games.rock_paper_scissors_camera(lambda: "gun", said.append, rng=FixedRng(choice="rock"))
    assert won is False
    assert any("couldn't get a clear look" in s for s in said)


class FixedSampleRng(FixedRng):
    """Adds .sample() on top of FixedRng, for trivia's question selection."""

    def sample(self, population, k):
        return list(population)[:k]


def test_trivia_all_correct():
    said = []
    # First 2 _TRIVIA entries: Mars, Pacific.
    won = games.trivia(Scripted(["it's mars", "the pacific ocean"]), said.append, rng=FixedSampleRng(), rounds=2)
    assert won == 2
    assert any("Correct!" in s for s in said)
    assert any("2 out of 2" in s for s in said)


def test_trivia_wrong_answer_reveals_it():
    said = []
    won = games.trivia(Scripted(["not sure"]), said.append, rng=FixedSampleRng(), rounds=1)
    assert won == 0
    assert any("Not quite" in s and "mars" in s for s in said)


def test_word_guess_win():
    said = []
    # FixedRng.choice always returns "scissors" by default; override to a
    # real word from _WORDS so the reveal logic below has something to guess.
    rng = FixedRng(choice="python")
    replies = ["p", "y", "t", "h", "o", "n"]
    won = games.word_guess(Scripted(replies), said.append, rng=rng, max_tries=6)
    assert won is True
    assert any("python" in s.lower() for s in said)


def test_word_guess_runs_out_of_tries():
    said = []
    rng = FixedRng(choice="python")
    won = games.word_guess(Scripted(["z", "q", "x"]), said.append, rng=rng, max_tries=3)
    assert won is False
    assert any("Out of misses" in s for s in said)


def test_word_guess_ignores_repeated_letter():
    said = []
    rng = FixedRng(choice="python")
    won = games.word_guess(Scripted(["p", "p", "y", "t", "h", "o", "n"]), said.append, rng=rng, max_tries=6)
    assert won is True
    assert any("Already tried" in s for s in said)


# -- Phase 10 games ---------------------------------------------------------

def test_parse_number_sequence():
    assert games.parse_number_sequence("one, three, one") == [1, 3, 1]
    assert games.parse_number_sequence("two two") == [2, 2]
    assert games.parse_number_sequence("3, 1") == [3, 1]
    assert games.parse_number_sequence("no idea") == []
    assert games.parse_number_sequence(None) == []
    assert games.parse_number_sequence("") == []


def test_memory_cards_perfect_run():
    said = []
    # FixedRng.choice returns 4 (from _MEMORY_POOL) every time, so the
    # sequence grows [4,4] -> [4,4,4] -> [4,4,4,4]... and the player repeats
    # each one back in full.
    rng = FixedRng(choice=4)
    replies = ["four four", "four four four", "four four four four"]
    rounds = games.memory_cards(Scripted(replies), said.append, rng=rng, max_rounds=3)
    assert rounds == 3
    assert any("Perfect run" in s for s in said)


def test_memory_cards_wrong_answer_stops_run():
    said = []
    rng = FixedRng(choice=4)
    # Round 1 correct ([4,4]), then round 2: sequence is [4,4,4] but player
    # says "three three" -- run stops at 1 round.
    rounds = games.memory_cards(Scripted(["four four", "three three"]), said.append, rng=rng, max_rounds=3)
    assert rounds == 1
    assert any("Not quite" in s for s in said)


def test_memory_cards_missed_hear_gets_one_retry():
    said = []
    rng = FixedRng(choice=4)
    # Round 1: silence, retry catches "four four". Round 2: silence again,
    # retry catches "four four four". Both rounds complete.
    rounds = games.memory_cards(Scripted([None, "four four", None, "four four four"]), said.append, rng=rng, max_rounds=2)
    assert rounds == 2
    assert any("didn't catch" in s for s in said)


def test_hide_and_seek_found():
    said = []
    won = games.hide_and_seek(Scripted(["found you!"]), said.append, rng=FixedRng(choice="behind the bookshelf"))
    assert won is True
    assert any("found me" in s for s in said)


def test_hide_and_seek_gives_up():
    said = []
    won = games.hide_and_seek(Scripted(["where are you", "hmm"]), said.append, rng=FixedRng(choice="behind the bookshelf"))
    assert won is False
    assert any("got away" in s for s in said)


def test_hide_and_seek_second_try_can_find():
    said = []
    won = games.hide_and_seek(Scripted(["no idea", "found you"]), said.append, rng=FixedRng(choice="behind the bookshelf"))
    assert won is True


class FakeClock:
    """Injectable clock for reaction_time. reaction_time calls the clock
    twice (start of the measurement, then after the reply), so the stub
    returns sequential values -- the second minus the first is the elapsed
    reaction time the game sees."""

    def __init__(self, start, end):
        self.values = [start, end]
        self.i = 0

    def __call__(self):
        value = self.values[min(self.i, len(self.values) - 1)]
        self.i += 1
        return value


def test_reaction_time_fast_win():
    said = []
    won = games.reaction_time(Scripted(["go"]), said.append, now_fn=FakeClock(0.0, 0.4))
    assert won is True
    assert any("Blazing fast" in s for s in said)


def test_reaction_time_slow_is_a_loss():
    said = []
    won = games.reaction_time(Scripted(["go"]), said.append, now_fn=FakeClock(0.0, 9.0))
    assert won is False
    assert any("slow" in s for s in said)


def test_reaction_time_missed_go():
    said = []
    won = games.reaction_time(Scripted([None]), said.append, now_fn=FakeClock(0.0, 0.0))
    assert won is False
    assert any("missed it" in s for s in said)


def test_target_shoot_win_inside_window():
    said = []
    won = games.target_shoot(Scripted(["shoot"]), said.append, now_fn=FakeClock(0.0, 1.0))
    assert won is True
    assert any("Bullseye" in s for s in said)


def test_target_shoot_too_early_is_a_loss():
    said = []
    won = games.target_shoot(Scripted(["shoot"]), said.append, now_fn=FakeClock(0.0, 0.1))
    assert won is False
    assert any("too early" in s for s in said)


def test_target_shoot_too_late_is_a_loss():
    said = []
    won = games.target_shoot(Scripted(["shoot"]), said.append, now_fn=FakeClock(0.0, 5.0))
    assert won is False
    assert any("too slow" in s for s in said)


def test_target_shoot_missed_entirely():
    said = []
    won = games.target_shoot(Scripted([None]), said.append, now_fn=FakeClock(0.0, 1.0))
    assert won is False
    assert any("didn't take the shot" in s for s in said)


def test_target_shoot_accepts_fire_and_bang_too():
    for word in ("fire", "bang"):
        said = []
        won = games.target_shoot(Scripted([word]), said.append, now_fn=FakeClock(0.0, 1.0))
        assert won is True, f"'{word}' should count as taking the shot"


def test_target_shoot_custom_window():
    said = []
    won = games.target_shoot(Scripted(["shoot"]), said.append, now_fn=FakeClock(0.0, 1.5), window=(0.4, 1.0))
    assert won is False
    assert any("too slow" in s for s in said)


# -- camera-based Quick Draw (nikki/vision_games.watch_for_gesture) --------


def test_target_shoot_camera_win_inside_window():
    said = []
    won = games.target_shoot_camera(lambda max_wait_s: 1.0, said.append)
    assert won is True
    assert any("Bullseye" in s for s in said)


def test_target_shoot_camera_too_early_is_a_loss():
    said = []
    won = games.target_shoot_camera(lambda max_wait_s: 0.1, said.append)
    assert won is False
    assert any("too early" in s for s in said)


def test_target_shoot_camera_too_late_is_a_loss():
    said = []
    won = games.target_shoot_camera(lambda max_wait_s: 5.0, said.append)
    assert won is False
    assert any("too slow" in s for s in said)


def test_target_shoot_camera_gesture_never_seen():
    said = []
    won = games.target_shoot_camera(lambda max_wait_s: None, said.append)
    assert won is False
    assert any("didn't take the shot" in s for s in said)


def test_target_shoot_camera_custom_window():
    said = []
    won = games.target_shoot_camera(lambda max_wait_s: 1.5, said.append, window=(0.4, 1.0))
    assert won is False
    assert any("too slow" in s for s in said)


def test_target_shoot_camera_passes_window_slack_to_watch_fn():
    captured = {}

    def watch_fn(max_wait_s):
        captured["max_wait_s"] = max_wait_s
        return 1.0

    games.target_shoot_camera(watch_fn, lambda *_: None, window=(0.4, 2.0))
    assert captured["max_wait_s"] == 3.0  # high (2.0) + 1.0s slack

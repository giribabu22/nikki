"""Simple voice mini-games. Pure game logic is separated from I/O so it's
testable: every game takes a `listen_fn` (typically stt.listen, now with its
own timeout so a silent room can't hang a game) and a `say_fn` (tts.say).

Games are short, forgiving, and loss-friendly -- they're for fun, so losing
is phrased playfully and the pet never gets frustrated.

Phase 10 adds three more games in this same shape -- hide-and-seek (a
voice/timer variant, since there's no pointer-tracking awareness), memory
cards (Simon-style sequence recall), and reaction time -- which commands.py
registers behind the Close-Friend relationship gate (Phase 6). target_shoot
is a later addition in the same shape and gate -- reaction_time's timing
idea themed as a quick-draw duel, with a window instead of a ceiling so
firing too early loses too, not just too late.
"""
from __future__ import annotations

import random
import re
import time

_NUMBER_WORDS = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
    "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
}


def parse_number(text: str | None) -> int | None:
    """Pull a 1-10 number out of a spoken phrase ("seven", "the number is
    3", "I pick 9!", ...). Returns None if nothing parseable is present.
    Defined on top of parse_number_sequence so the two parsers can never
    drift apart -- this one just takes the first match."""
    numbers = parse_number_sequence(text)
    return numbers[0] if numbers else None


def guess_the_number(listen_fn, say_fn, rng=None, max_tries: int = 3) -> bool:
    """The pet thinks of 1-10; the player gets up to max_tries guesses with
    high/low hints. Returns True if the player won."""
    rng = rng or random
    target = rng.randint(1, 10)
    say_fn("I'm thinking of a number between one and ten. You get three guesses. What's your first guess?")
    won = False
    for attempt in range(max_tries):
        guess = parse_number(listen_fn())
        if guess is None:
            say_fn("I didn't catch a number. Let's try again.")
            continue
        if guess == target:
            say_fn(f"Yes! It was {target}. You got it!")
            won = True
            break
        if attempt == max_tries - 1:
            say_fn(f"Out of guesses. I was thinking of {target}.")
        else:
            say_fn("Higher." if guess < target else "Lower.")
    return won


_TRIVIA = [
    ("What planet is known as the Red Planet?", "mars"),
    ("What's the largest ocean on Earth?", "pacific"),
    ("How many continents are there?", "seven"),
    ("What's the chemical symbol for gold?", "au"),
    ("Who painted the Mona Lisa?", "da vinci"),
    ("What's the capital of France?", "paris"),
    ("How many strings does a standard guitar have?", "six"),
    ("What's the tallest mountain in the world?", "everest"),
    ("What language has the most native speakers?", "mandarin"),
    ("What's the smallest prime number?", "two"),
]

_WORDS = ["python", "keyboard", "sunshine", "guitar", "mountain", "library", "puzzle", "whisper"]


def trivia(listen_fn, say_fn, rng=None, rounds: int = 3) -> int:
    """Asks `rounds` random trivia questions, one at a time. A round is a
    win if the spoken answer contains the expected answer (loose match, so
    "it's mars" still counts). Returns how many rounds the player won."""
    rng = rng or random
    questions = rng.sample(_TRIVIA, min(rounds, len(_TRIVIA)))
    say_fn(f"Trivia time! {len(questions)} questions, here we go.")
    wins = 0
    for question, answer in questions:
        say_fn(question)
        reply = (listen_fn() or "").lower()
        if answer in reply:
            say_fn("Correct!")
            wins += 1
        else:
            say_fn(f"Not quite -- it was {answer}.")
    say_fn(f"You got {wins} out of {len(questions)}.")
    return wins


def word_guess(listen_fn, say_fn, rng=None, max_tries: int = 6) -> bool:
    """Hangman-style word-guess: the pet picks a word and reveals it as
    blanks; the player guesses one letter at a time. Returns True if the
    word was fully revealed before running out of tries."""
    rng = rng or random
    word = rng.choice(_WORDS)
    revealed = ["_"] * len(word)
    guessed_letters: set[str] = set()
    say_fn(f"I'm thinking of a {len(word)}-letter word. Guess a letter at a time. You have {max_tries} misses allowed.")
    misses = 0
    while misses < max_tries and "_" in revealed:
        say_fn(f"So far: {' '.join(revealed)}")
        reply = (listen_fn() or "").strip().lower()
        letter = next((ch for ch in reply if ch.isalpha()), None)
        if letter is None:
            say_fn("I didn't catch a letter. Try again.")
            continue
        if letter in guessed_letters:
            say_fn("Already tried that one.")
            continue
        guessed_letters.add(letter)
        if letter in word:
            for i, ch in enumerate(word):
                if ch == letter:
                    revealed[i] = letter
            say_fn("Nice, that's in there!")
        else:
            misses += 1
            say_fn(f"Nope. {max_tries - misses} misses left.")
    won = "_" not in revealed
    if won:
        say_fn(f"You got it -- {word}!")
    else:
        say_fn(f"Out of misses. The word was {word}.")
    return won


def rock_paper_scissors(listen_fn, say_fn, rng=None) -> bool:
    """Rock-paper-scissors, one throw. Returns True if the player won."""
    rng = rng or random
    moves = {"rock": "rock", "paper": "paper", "scissors": "scissors"}
    say_fn("Rock, paper, or scissors? Say your move.")
    for _ in range(3):  # a few tries to catch a fumbled answer
        choice = None
        for word in moves:
            if word in (listen_fn() or "").lower():
                choice = word
                break
        if choice is not None:
            break
    else:
        say_fn("No move that time. Let's just call it a tie.")
        return False
    pet = rng.choice(list(moves))
    say_fn(f"I play {pet}.")
    if choice == pet:
        say_fn("Tie! We both picked the same thing.")
        return False
    beats = {"rock": "scissors", "scissors": "paper", "paper": "rock"}
    if beats[choice] == pet:
        say_fn(f"{choice} beats {pet}. You win this round!")
        return True
    say_fn(f"{pet} beats {choice}. I win this round!")
    return False


def rock_paper_scissors_camera(capture_fn, say_fn, rng=None) -> bool:
    """Camera version of rock_paper_scissors: watches your hand shape via
    capture_fn() (nikki/vision_games.read_gesture in real use) instead of a
    spoken word, and speaks back what it saw before announcing the winner --
    same win/tie lines and beats table as the voice version, just a
    different input source."""
    rng = rng or random
    moves = ("rock", "paper", "scissors")
    say_fn("Rock, paper, or scissors? Show me your hand!")
    choice = capture_fn()
    if choice not in moves:
        say_fn("I couldn't get a clear look at your hand -- let's call it a tie.")
        return False
    say_fn(f"I see {choice}!")
    pet = rng.choice(moves)
    say_fn(f"I play {pet}.")
    if choice == pet:
        say_fn("Tie! We both picked the same thing.")
        return False
    beats = {"rock": "scissors", "scissors": "paper", "paper": "rock"}
    if beats[choice] == pet:
        say_fn(f"{choice} beats {pet}. You win this round!")
        return True
    say_fn(f"{pet} beats {choice}. I win this round!")
    return False


_RPS_BEATS = {"rock": "scissors", "scissors": "paper", "paper": "rock"}
_RPS_WORDS = {"rock": "rock", "stone": "rock", "paper": "paper", "scissors": "scissors", "scissor": "scissors"}


def parse_rps_move(text: str | None) -> str | None:
    """rock / paper / scissors from a spoken answer ("stone" and "scissor"
    count), or None."""
    for word in re.findall(r"[a-z]+", (text or "").lower()):
        if word in _RPS_WORDS:
            return _RPS_WORDS[word]
    return None


def rock_paper_scissors_match(capture_fn, listen_fn, say_fn, rng=None, first_to: int = 2, max_rounds: int = 5) -> bool:
    """A best-of-three match. Each round counts down ("Rock, paper,
    scissors... shoot!") and only then reads your hand with capture_fn
    (None without a camera): starting to watch the moment she asked used to
    catch a hand resting in view as "paper" before you'd thrown anything.
    If the camera can't see a clear shape, you can just say your move.
    Returns True if you won the match."""
    rng = rng or random
    moves = ("rock", "paper", "scissors")
    you = me = 0
    say_fn(f"First to {first_to} wins. Get your hand ready!")
    for _ in range(max_rounds):
        say_fn("Rock, paper, scissors... shoot!")
        choice = capture_fn() if capture_fn is not None else None
        if choice not in moves:
            say_fn("I couldn't see your hand. Just say it: rock, paper, or scissors?" if capture_fn is not None
                   else "Rock, paper, or scissors?")
            choice = parse_rps_move(listen_fn())
        if choice is None:
            say_fn("I missed that one, let's go again.")
            continue
        pet = rng.choice(moves)
        if choice == pet:
            say_fn(f"We both threw {choice}. Tie!")
        elif _RPS_BEATS[choice] == pet:
            you += 1
            say_fn(f"Your {choice} beats my {pet}! That's {you} to {me}.")
        else:
            me += 1
            say_fn(f"My {pet} beats your {choice}. That's {you} to {me}.")
        if you >= first_to or me >= first_to:
            break
    if you > me:
        say_fn(f"You win the match, {you} to {me}! Rematch any time.")
        return True
    if me > you:
        say_fn(f"I win, {me} to {you}! Want a rematch?")
        return False
    say_fn(f"It's a draw, {you} all. Good game!")
    return False


# --- Phase 10 games (Close-Friend gate in commands.py) --------------------

_NUMBER_NAMES = {value: name for name, value in _NUMBER_WORDS.items()}
_HIDING_SPOTS = ["behind the bookshelf", "under the desk", "in the closet", "behind the curtains"]
_MEMORY_POOL = [1, 2, 3, 4]  # spoken as one/two/three/four


def parse_number_sequence(text: str | None) -> list[int]:
    """Pull every 1-10 number out of a phrase, in order ("one, three, one"
    -> [1, 3, 1]). Empty list if nothing parseable -- the sequence version
    of parse_number for the memory-cards game."""
    if not text:
        return []
    numbers = []
    for token in re.findall(r"\d+|[a-z]+", text.lower()):
        if token in _NUMBER_WORDS:
            numbers.append(_NUMBER_WORDS[token])
        elif token.isdigit():
            value = int(token)
            if 1 <= value <= 10:
                numbers.append(value)
    return numbers


def _say_sequence(say_fn, seq: list[int]) -> None:
    say_fn(", ".join(_NUMBER_NAMES[n] for n in seq))


def memory_cards(listen_fn, say_fn, rng=None, max_rounds: int = 5, start_length: int = 2) -> int:
    """Simon-style memory game: Nikki recites a growing sequence of numbers
    and the player repeats it back in order. Each correct repeat grows the
    sequence by one. Returns how many rounds were completed before the first
    mistake (or the full run). One re-listen is offered when nothing is
    heard, so a mic hiccup isn't an automatic loss."""
    rng = rng or random
    seq = [rng.choice(_MEMORY_POOL) for _ in range(start_length)]
    rounds = 0
    say_fn("Memory cards! I'll say a sequence of numbers -- repeat it back to me. Here we go.")
    while rounds < max_rounds:
        say_fn(f"Round {rounds + 1}: ")
        _say_sequence(say_fn, seq)
        reply = parse_number_sequence(listen_fn())
        if not reply:
            say_fn("I didn't catch that. One more try.")
            reply = parse_number_sequence(listen_fn())
        if not reply:
            say_fn("Still didn't catch it. The sequence was " + ", ".join(_NUMBER_NAMES[n] for n in seq) + ".")
            break
        if reply == seq:
            rounds += 1
            if rounds < max_rounds:
                say_fn("Correct! The sequence grows.")
                seq.append(rng.choice(_MEMORY_POOL))
        else:
            say_fn("Not quite. The sequence was " + ", ".join(_NUMBER_NAMES[n] for n in seq) + ".")
            break
    if rounds == max_rounds:
        say_fn("Perfect run! You aced every round.")
    return rounds


def hide_and_seek(listen_fn, say_fn, rng=None, tries: int = 2) -> bool:
    """The pet hides (a voice/timer variant -- no pointer-tracking awareness
    exists, so it hides behind a spoken countdown); the player must say
    "found you" within `tries` listens. Returns True if found."""
    rng = rng or random
    spot = rng.choice(_HIDING_SPOTS)
    say_fn("Hide and seek! Count down with me: three... two... one... I'm hidden!")
    for attempt in range(tries):
        reply = (listen_fn() or "").lower()
        if "found" in reply or "got you" in reply:
            say_fn(f"You found me! I was hiding {spot}.")
            return True
        if attempt == 0:
            say_fn("Getting warm... keep looking!")
    say_fn(f"I got away! I was hiding {spot}. Nice try though.")
    return False


def reaction_time(listen_fn, say_fn, now_fn=None, threshold: float = 3.0) -> bool:
    """How fast can you say "go" after Nikki says "Go!". `now_fn` (default
    time.monotonic) is injectable so tests can pin the elapsed time. The
    threshold is generous because TTS + mic add real latency. Returns True
    if the reply landed in time."""
    now = now_fn or time.monotonic
    say_fn("Reaction time! Say 'go' the moment I say Go. Ready?")
    say_fn("Go!")
    start = now()
    reply = (listen_fn() or "").lower()
    elapsed = now() - start
    if "go" in reply or "now" in reply:
        if elapsed <= threshold:
            say_fn(f"Blazing fast -- {elapsed:.1f} seconds!")
            return True
        say_fn(f"{elapsed:.1f} seconds. A little slow, but you got there.")
        return False
    say_fn("You missed it! I said Go!")
    return False


def target_shoot(listen_fn, say_fn, now_fn=None, window: tuple[float, float] = (0.4, 2.0)) -> bool:
    """A timing twist on reaction_time: the target's only up for a window,
    so both too fast (jumping the gun before it's really there) and too
    slow (missed it) lose -- only a "shoot"/"fire" landing inside
    (window[0], window[1]) seconds wins. `now_fn` (default time.monotonic)
    is injectable so tests can pin the elapsed time."""
    now = now_fn or time.monotonic
    say_fn("Quick draw! I'll say Target -- then say 'shoot', not too early, not too late.")
    say_fn("Target!")
    start = now()
    reply = (listen_fn() or "").lower()
    elapsed = now() - start
    if "shoot" not in reply and "fire" not in reply and "bang" not in reply:
        say_fn("You didn't take the shot!")
        return False
    low, high = window
    if elapsed < low:
        say_fn(f"Whoa, itchy trigger finger -- {elapsed:.1f} seconds, too early!")
        return False
    if elapsed > high:
        say_fn(f"{elapsed:.1f} seconds -- too slow, the target's gone!")
        return False
    say_fn(f"Bullseye! {elapsed:.1f} seconds, right on target!")
    return True


def target_shoot_camera(watch_fn, say_fn, window: tuple[float, float] = (0.4, 2.0)) -> bool:
    """Camera version of target_shoot: instead of listening for a spoken
    "shoot", watch_fn(max_wait_s=...) (nikki/vision_games.watch_for_gesture
    in real use) watches the camera for a finger-gun point and returns how
    long that took, or None if it never happened. Same too-early/too-slow/
    bullseye message shape and timing window as the voice version -- only
    the input source changed."""
    say_fn("Quick draw! I'll say Target -- then point your finger like a gun, not too early, not too late.")
    say_fn("Target!")
    low, high = window
    elapsed = watch_fn(max_wait_s=high + 1.0)  # a little slack past the window so "too slow" is distinguishable from "never happened"
    if elapsed is None:
        say_fn("You didn't take the shot!")
        return False
    if elapsed < low:
        say_fn(f"Whoa, itchy trigger finger -- {elapsed:.1f} seconds, too early!")
        return False
    if elapsed > high:
        say_fn(f"{elapsed:.1f} seconds -- too slow, the target's gone!")
        return False
    say_fn(f"Bullseye! {elapsed:.1f} seconds, right on target!")
    return True

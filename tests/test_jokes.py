"""Tests for nikki/companion/jokes.py."""
from nikki.companion import jokes


def test_jokes_list_is_non_empty():
    assert len(jokes.JOKES) > 0


def test_every_joke_is_a_non_empty_string():
    for joke in jokes.JOKES:
        assert isinstance(joke, str)
        assert joke.strip()


def test_jokes_list_has_no_duplicates():
    assert len(jokes.JOKES) == len(set(jokes.JOKES))


def test_random_joke_returns_one_from_the_list():
    for _ in range(20):
        assert jokes.random_joke() in jokes.JOKES

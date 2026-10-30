"""Tests for nikki/automation/calc.py -- the safe spoken-arithmetic
evaluator. Security-relevant: input comes from an open microphone, so the
AST-restricted evaluator must reject anything beyond plain arithmetic
(names, calls, attribute access, comprehensions, ...), not just handle the
happy path."""
import pytest

from nikki.automation import calc


# -- _normalize (word -> operator symbol) -----------------------------------


def test_normalize_plus_minus_times_divided_by():
    assert calc._normalize("2 plus 2") == "2 + 2"
    assert calc._normalize("5 minus 3") == "5 - 3"
    assert calc._normalize("4 times 6") == "4 * 6"
    assert calc._normalize("4 multiplied by 6") == "4 * 6"
    assert calc._normalize("10 divided by 2") == "10 / 2"
    assert calc._normalize("10 over 2") == "10 / 2"
    assert calc._normalize("10 mod 3") == "10 % 3"
    assert calc._normalize("10 modulo 3") == "10 % 3"
    assert calc._normalize("2 to the power of 3") == "2 ** 3"


def test_normalize_point_becomes_decimal():
    # _normalize only maps operator WORDS to symbols -- it does not convert
    # number words ("forty seven") to digits, so "point" between two
    # digit groups is what makes "1 point 5" parseable as 1.5.
    assert calc._normalize("1 point 5") == "1.5"


def test_normalize_is_case_insensitive():
    assert calc._normalize("2 PLUS 2") == "2 + 2"


# -- _safe_eval / calculate: allowed arithmetic ------------------------------


def test_calculate_basic_addition(monkeypatch):
    said = []
    monkeypatch.setattr(calc.tts, "say", lambda text: said.append(text))
    assert calc.calculate("2 + 2") == 4
    assert said == ["That's 4"]


def test_calculate_digit_expression(monkeypatch):
    monkeypatch.setattr(calc.tts, "say", lambda text: None)
    assert calc.calculate("47 times 2") == 94


def test_calculate_number_words_are_not_understood(monkeypatch):
    # _normalize doesn't convert number words to digits ("forty seven" stays
    # as-is), so a fully spelled-out number is invalid syntax once parsed --
    # correctly falls back to the "couldn't work out" response rather than
    # silently misinterpreting it.
    said = []
    monkeypatch.setattr(calc.tts, "say", lambda text: said.append(text))
    assert calc.calculate("forty seven times two") is None
    assert "couldn't work out" in said[0]


def test_calculate_operator_precedence(monkeypatch):
    monkeypatch.setattr(calc.tts, "say", lambda text: None)
    assert calc.calculate("2 + 3 * 4") == 14


def test_calculate_decimal_point(monkeypatch):
    monkeypatch.setattr(calc.tts, "say", lambda text: None)
    assert calc.calculate("1 point 5 + 1") == 2.5


def test_calculate_unary_minus(monkeypatch):
    monkeypatch.setattr(calc.tts, "say", lambda text: None)
    assert calc.calculate("-5 + 10") == 5


def test_calculate_power(monkeypatch):
    monkeypatch.setattr(calc.tts, "say", lambda text: None)
    assert calc.calculate("2 to the power of 10") == 1024


def test_calculate_modulo(monkeypatch):
    monkeypatch.setattr(calc.tts, "say", lambda text: None)
    assert calc.calculate("10 mod 3") == 1


def test_calculate_result_is_spoken_compactly(monkeypatch):
    said = []
    monkeypatch.setattr(calc.tts, "say", lambda text: said.append(text))
    calc.calculate("10 / 4")
    assert said == ["That's 2.5"]


# -- rejection: anything beyond plain arithmetic -----------------------------


@pytest.mark.parametrize(
    "expression",
    [
        "__import__('os').system('echo hi')",
        "os.system('echo hi')",
        "open('secret.txt')",
        "[x for x in range(10)]",
        "1 if True else 2",
        "(lambda: 1)()",
        "a + 1",  # bare name
        "print(1)",
    ],
)
def test_calculate_rejects_anything_beyond_arithmetic(monkeypatch, expression):
    said = []
    monkeypatch.setattr(calc.tts, "say", lambda text: said.append(text))
    assert calc.calculate(expression) is None
    assert said and "couldn't work out" in said[0]


def test_calculate_rejects_division_by_zero(monkeypatch):
    said = []
    monkeypatch.setattr(calc.tts, "say", lambda text: said.append(text))
    assert calc.calculate("1 / 0") is None
    assert "couldn't work out" in said[0]


def test_calculate_rejects_garbage_input(monkeypatch):
    monkeypatch.setattr(calc.tts, "say", lambda text: None)
    assert calc.calculate("banana banana") is None

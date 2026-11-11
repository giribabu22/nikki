"""P0-T6: the per-stage latency record behind the debug HUD's latency line."""
import pytest

from nikki.core import latency


@pytest.fixture(autouse=True)
def _clean():
    latency.reset()
    yield
    latency.reset()


def test_nothing_recorded_reads_as_dashes():
    assert latency.summary() == {"stt": None, "llm": None, "tts": None, "turn": None}
    assert latency.describe() == "stt --  llm --  tts --  turn --"


def test_last_and_rolling_mean_over_the_window():
    for i in range(1, 16):  # 15 samples; only the last 10 count
        latency.record("stt", float(i))
    assert latency.summary()["stt"] == (15.0, pytest.approx(10.5))
    assert latency.describe().startswith("stt 15.0s/10.5s")


def test_a_turn_runs_from_the_phrase_end_to_the_first_line_playing():
    latency.heard(now=100.0)
    latency.playing(now=102.5)
    assert latency.summary()["turn"] == (2.5, 2.5)


def test_an_unprompted_line_closes_no_turn_and_a_turn_closes_once():
    latency.playing(now=50.0)  # a reminder with nobody having spoken
    assert latency.summary()["turn"] is None
    latency.heard(now=100.0)
    latency.playing(now=101.0)
    latency.playing(now=109.0)  # the reply's second sentence
    assert latency.summary()["turn"] == (1.0, 1.0)


def test_a_phrase_with_no_reply_does_not_make_a_later_line_a_slow_turn():
    latency.heard(now=100.0)
    latency.playing(now=100.0 + latency.MAX_TURN_S + 1)  # a reminder, much later
    assert latency.summary()["turn"] is None
    latency.playing(now=300.0)  # and the stale mark is gone
    assert latency.summary()["turn"] is None

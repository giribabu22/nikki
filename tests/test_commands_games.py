"""Tests for the _game_listen fix (commands.py): voice games were cutting
off / missing spoken answers because every game turn reused stt.listen's
short tap-to-talk defaults (phrase_time_limit=4, timeout=5) and the pet's
status stayed stuck on "thinking" for the whole multi-turn game, giving no
visible cue for when to speak. _game_listen widens the listen window and
flips status to "listening" (with the mic-waveform meter, when wired up)
around each turn."""
from types import SimpleNamespace

from nikki.automation import commands
from nikki.interaction import stt


class _Bus:
    def __init__(self):
        self.events = []

    def publish(self, name, **payload):
        self.events.append((name, payload))


class _LevelMeter:
    def __init__(self):
        self.started = 0
        self.stopped = 0

    def start(self):
        self.started += 1

    def stop(self):
        self.stopped += 1


def test_game_listen_uses_a_wider_window_than_the_default(monkeypatch):
    calls = []
    monkeypatch.setattr(stt, "listen", lambda **kw: calls.append(kw) or "hello")
    state = SimpleNamespace(bus=None, level_meter=None)
    result = commands._game_listen(state)()
    assert result == "hello"
    assert calls == [{"phrase_time_limit": 8, "timeout": 8}]


def test_game_listen_flips_status_around_the_call(monkeypatch):
    bus = _Bus()
    state = SimpleNamespace(bus=bus, level_meter=None)

    def _fake_listen(**_kw):
        # status should already be "listening" while the game is waiting
        # on an answer, not stuck on "thinking" for the whole session.
        assert bus.events == [("state_changed", {"status": "listening"})]
        return "answer"

    monkeypatch.setattr(stt, "listen", _fake_listen)
    commands._game_listen(state)()
    assert bus.events == [
        ("state_changed", {"status": "listening"}),
        ("state_changed", {"status": "thinking"}),
    ]


def test_game_listen_drives_the_level_meter(monkeypatch):
    monkeypatch.setattr(stt, "listen", lambda **kw: "answer")
    meter = _LevelMeter()
    state = SimpleNamespace(bus=None, level_meter=meter)
    commands._game_listen(state)()
    assert meter.started == 1
    assert meter.stopped == 1


def test_game_listen_restores_status_and_meter_even_on_exception(monkeypatch):
    def _boom(**_kw):
        raise RuntimeError("mic error")

    monkeypatch.setattr(stt, "listen", _boom)
    bus = _Bus()
    meter = _LevelMeter()
    state = SimpleNamespace(bus=bus, level_meter=meter)
    listen_fn = commands._game_listen(state)
    try:
        listen_fn()
    except RuntimeError:
        pass
    assert meter.stopped == 1
    assert bus.events[-1] == ("state_changed", {"status": "thinking"})


def test_game_listen_tolerates_no_bus_or_meter(monkeypatch):
    # commands.handle() can run without ui.py wired up (e.g. these tests) --
    # state.bus/state.level_meter default to None, and _game_listen must not
    # blow up on either.
    monkeypatch.setattr(stt, "listen", lambda **kw: "answer")
    state = SimpleNamespace(bus=None, level_meter=None)
    assert commands._game_listen(state)() == "answer"


# -- integration: a game voice command actually uses _game_listen ----------


def test_play_trivia_routes_through_game_listen(monkeypatch, tmp_path):
    monkeypatch.setattr(commands.history, "record", lambda *_a, **_k: None)
    monkeypatch.setattr(commands.tts, "say", lambda *_a, **_k: None)

    captured = {}

    def fake_trivia(listen_fn, say_fn, rng=None, rounds=3):
        captured["listen_fn"] = listen_fn
        listen_fn()  # exercise it like the real game loop would
        return 1  # a "win" so _play_game's affection/game_win path also runs

    monkeypatch.setattr(commands.games, "trivia", fake_trivia)
    monkeypatch.setattr(commands.stt, "listen", lambda **kw: "mars")

    bus = _Bus()
    state = SimpleNamespace(
        muted=False,
        bus=bus,
        level_meter=None,
        affection=SimpleNamespace(record=lambda *_a, **_k: None),
    )
    commands.handle("play trivia", None, state)

    assert captured["listen_fn"] is not commands.stt.listen  # wrapped, not the raw default
    assert ("state_changed", {"status": "listening"}) in bus.events
    assert ("state_changed", {"status": "thinking"}) in bus.events
    assert ("game_win", {"game": "trivia"}) in bus.events


def test_hide_and_seek_brackets_the_game_with_start_and_end_events(monkeypatch):
    """The pet actually disappears/reappears for hide-and-seek (see
    ui_reactions.py's _on_hide_and_seek_start/_end) -- commands.py must
    publish hide_and_seek_start before the game runs and hide_and_seek_end
    (with the outcome) after, regardless of whether the player found it."""
    monkeypatch.setattr(commands.history, "record", lambda *_a, **_k: None)
    monkeypatch.setattr(commands.tts, "say", lambda *_a, **_k: None)
    monkeypatch.setattr(commands.games, "hide_and_seek", lambda listen_fn, say_fn, rng=None, tries=2: True)

    bus = _Bus()
    state = SimpleNamespace(
        muted=False,
        bus=bus,
        level_meter=None,
        affection=SimpleNamespace(record=lambda *_a, **_k: None, unlocked_for=lambda tier: True),
    )
    commands.handle("play hide and seek", None, state)

    names = [name for name, _ in bus.events]
    assert "hide_and_seek_start" in names
    assert names.index("hide_and_seek_start") < names.index("hide_and_seek_end")
    assert ("hide_and_seek_end", {"found": True}) in bus.events
    assert ("game_win", {"game": "hide and seek"}) in bus.events


def test_hide_and_seek_gave_up_publishes_found_false(monkeypatch):
    monkeypatch.setattr(commands.history, "record", lambda *_a, **_k: None)
    monkeypatch.setattr(commands.tts, "say", lambda *_a, **_k: None)
    monkeypatch.setattr(commands.games, "hide_and_seek", lambda listen_fn, say_fn, rng=None, tries=2: False)

    bus = _Bus()
    state = SimpleNamespace(
        muted=False,
        bus=bus,
        level_meter=None,
        affection=SimpleNamespace(record=lambda *_a, **_k: None, unlocked_for=lambda tier: True),
    )
    commands.handle("play hide and seek", None, state)

    assert ("hide_and_seek_end", {"found": False}) in bus.events
    assert ("game_loss", {"game": "hide and seek"}) in bus.events


def test_hide_and_seek_below_tier_never_publishes_events(monkeypatch):
    """Gated at Close Friend like the other Phase-10 games -- below that
    tier it should decline and never touch the bus at all."""
    monkeypatch.setattr(commands.tts, "say", lambda *_a, **_k: None)
    called = []
    monkeypatch.setattr(
        commands.games, "hide_and_seek", lambda *a, **k: called.append(1) or True
    )

    bus = _Bus()
    state = SimpleNamespace(
        muted=False,
        bus=bus,
        level_meter=None,
        affection=SimpleNamespace(unlocked_for=lambda tier: False),
    )
    commands.handle("play hide and seek", None, state)

    assert called == []
    # user_said goes out for every utterance (session journal); nothing
    # game-related may follow it.
    assert [name for name, _payload in bus.events] == ["user_said"]


def test_play_trivia_loss_publishes_game_loss_not_game_win(monkeypatch):
    monkeypatch.setattr(commands.history, "record", lambda *_a, **_k: None)
    monkeypatch.setattr(commands.tts, "say", lambda *_a, **_k: None)
    monkeypatch.setattr(commands.games, "trivia", lambda listen_fn, say_fn, rng=None, rounds=3: 0)  # a loss
    monkeypatch.setattr(commands.stt, "listen", lambda **kw: "no idea")

    bus = _Bus()
    state = SimpleNamespace(
        muted=False,
        bus=bus,
        level_meter=None,
        affection=SimpleNamespace(record=lambda *_a, **_k: None),
    )
    commands.handle("play trivia", None, state)

    assert ("game_loss", {"game": "trivia"}) in bus.events
    assert not any(name == "game_win" for name, _payload in bus.events)


# -- a garbled answer is asked for again, not scored as wrong ----------------------


def _scripted_listen(monkeypatch, results):
    """stt.listen stand-in returning (text, last_status) pairs in order."""
    script = iter(results)

    def _listen(**_kw):
        text, status = next(script)
        stt.last_status = status
        return text

    monkeypatch.setattr(stt, "last_status", None)
    monkeypatch.setattr(stt, "listen", _listen)


def test_game_listen_asks_again_when_words_were_heard_but_not_made_out(monkeypatch):
    said = []
    monkeypatch.setattr(commands.tts, "say", said.append)
    _scripted_listen(monkeypatch, [(None, "unclear"), ("mars", "heard")])
    assert commands._game_listen(SimpleNamespace(bus=None, level_meter=None))() == "mars"
    assert said == ["Sorry, say that again?"]


def test_game_listen_asks_again_only_once(monkeypatch):
    said = []
    monkeypatch.setattr(commands.tts, "say", said.append)
    _scripted_listen(monkeypatch, [(None, "unclear"), (None, "unclear")])
    assert commands._game_listen(SimpleNamespace(bus=None, level_meter=None))() is None
    assert said == ["Sorry, say that again?"]


def test_game_listen_does_not_ask_again_after_silence(monkeypatch):
    # Not answering is a legitimate move (and reaction-time games time it).
    said = []
    monkeypatch.setattr(commands.tts, "say", said.append)
    _scripted_listen(monkeypatch, [(None, "silence")])
    assert commands._game_listen(SimpleNamespace(bus=None, level_meter=None))() is None
    assert said == []

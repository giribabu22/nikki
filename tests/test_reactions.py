"""Tests for nikki/avatar/reactions.py -- the Phase 9 declarative reaction registry.

Every ported entry must produce the same output the old hardcoded ui.py
logic did (regression table, one case per migrated reaction): the line pools
were moved in verbatim, so this pins them plus their cooldowns/chances, and
covers the new click/double_click/meeting_started rows and the gating logic
(condition, cooldown, chance)."""
from nikki.avatar.reactions import BUILD_FAILURE_LINES, BUILD_SUCCESS_LINES, CHASE_START_LINES, DEATH_LINES, DOWNLOAD_COMPLETED_PREFIX, DRAG_ANNOYED_LINES, DRAG_FIRST_LINES, DOUBLE_CLICK_LINES, GAME_LOSS_LINES, GAME_WIN_LINES, GOTCHA_LINES, MEETING_STARTED_LINES, MUSIC_LINES, NOTIFICATION_PREFIX, PETTED_LINES, PRESENCE_LINES, PROXIMITY_LINES, REACTIONS, REVIVE_LINES, RUN_AWAY_LINES, SIT_BESIDE_LINES, SULK_LINES, WEATHER_RAIN_LINES, WEATHER_SNOW_LINES, WEATHER_SUNNY_LINES, WELCOME_BACK_LINES, condition_met, response_for


def _ctx(**overrides):
    ctx = {
        "status": "idle",
        "dragging": False,
        "wandering": False,
        "dancing": False,
        "last": {},
        "now": 1000.0,
        "roll": 0.0,
    }
    ctx.update(overrides)
    return ctx


# -- regression: ported entries match the old hardcoded behavior ------------

def test_proximity_entry_is_the_old_reaction():
    entry = REACTIONS["proximity"][0]
    assert entry["lines"] == PROXIMITY_LINES
    assert entry["cooldown_s"] == 600  # M8: was 25 (old _PROXIMITY_COOLDOWN_S); tuned from real-use data
    assert entry["condition"] == "idle_and_not_dragging"
    # Old code only reacted while idle and not being dragged.
    assert response_for("proximity", _ctx(status="listening")) is None
    assert response_for("proximity", _ctx(dragging=True)) is None


def test_music_entry_is_dance_only_no_speech():
    # Ambient reaction while music plays is now dance-only (no line) so
    # Nikki stays quiet between songs -- the actual comment moved to
    # "long_listening" (fires once per multi-song session, see below).
    entry = REACTIONS["music"][0]
    assert not entry.get("lines")
    assert entry["cooldown_s"] == 120
    assert entry["chance"] == 0.4  # old random 0.4 gate
    assert entry["animation"] == "dance"
    # Old gates: idle, not dragging, not wandering, not already dancing.
    assert response_for("music", _ctx(status="listening")) is None
    assert response_for("music", _ctx(dragging=True)) is None
    assert response_for("music", _ctx(wandering=True)) is None
    assert response_for("music", _ctx(dancing=True)) is None
    # Chance gate: roll above 0.4 means no dance this time.
    assert response_for("music", _ctx(roll=0.5)) is None
    assert response_for("music", _ctx(roll=0.2)) is not None


def test_long_listening_entry_speaks_the_old_music_lines():
    # The comment previously fired every ~2 minutes; now it's event-driven
    # (published only after web_actions.poll_song_change crosses the
    # long-listening song threshold) with the old MUSIC_LINES pool reused.
    entry = REACTIONS["long_listening"][0]
    assert entry["lines"] == MUSIC_LINES
    assert response_for("long_listening", _ctx()) is not None
    assert response_for("long_listening", _ctx(status="listening")) is None
    assert response_for("long_listening", _ctx(dragging=True)) is None


def test_presence_entry_is_the_old_reaction():
    entry = REACTIONS["presence"][0]
    assert entry["lines"] == PRESENCE_LINES
    assert entry["cooldown_s"] == 180  # old "at most every 3 minutes"
    assert entry["condition"] == "idle_and_not_dragging"
    assert response_for("presence", _ctx(status="thinking")) is None


def test_notification_entry_is_the_old_reaction():
    entry = REACTIONS["notification"][0]
    assert entry["prefix"] == NOTIFICATION_PREFIX
    assert entry["cooldown_s"] == 15  # old _NOTIFICATION_COOLDOWN_S
    assert entry["condition"] == "idle_and_not_dragging"
    assert response_for("notification", _ctx(status="listening")) is None


def test_drag_and_teased_entries_are_the_old_lines():
    assert REACTIONS["drag"][0]["lines"] == DRAG_FIRST_LINES
    assert REACTIONS["teased"][0]["lines"] == DRAG_ANNOYED_LINES
    # Drag/teased fire regardless of idle -- they happen while being held.
    assert response_for("drag", _ctx(status="idle")) is not None
    assert response_for("teased", _ctx(status="idle")) is not None


# -- new entries ------------------------------------------------------------

def test_click_entry_is_visual_jump():
    entry = REACTIONS["click"][0]
    assert entry["animation"] == "jump"
    assert entry.get("lines") == []  # visual only, no speech


def test_double_click_entry_is_surprised():
    entry = REACTIONS["double_click"][0]
    assert entry["animation"] == "surprised"
    assert entry["lines"] == DOUBLE_CLICK_LINES
    assert entry["lines"]


def test_meeting_started_entry_is_quiet_mode():
    entry = REACTIONS["meeting_started"][0]
    assert entry["action"] == "quiet_mode"
    assert entry["lines"] == MEETING_STARTED_LINES
    # A {text} placeholder formats the meeting name from the payload.
    assert any("{text}" in line for line in MEETING_STARTED_LINES)


def test_quick_draw_hit_entry_is_the_death_animation():
    entry = REACTIONS["quick_draw_hit"][0]
    assert entry["lines"] == DEATH_LINES
    assert entry["animation"] == "die"
    # Getting hit should interrupt whatever's happening, same as
    # build_success/build_failure -- not idle-gated, no cooldown.
    assert entry["cooldown_s"] == 0
    assert response_for("quick_draw_hit", _ctx(status="listening")) is not None
    assert REVIVE_LINES  # sanity: the revive pool exists and isn't empty


def test_game_win_entry_celebrates_and_is_not_idle_gated():
    entry = REACTIONS["game_win"][0]
    assert entry["lines"] == GAME_WIN_LINES
    assert entry["animation"] == "celebrate"
    assert entry["cooldown_s"] == 0
    assert response_for("game_win", _ctx(status="thinking")) is not None
    # Direct consequence of a game just played -- must not be swallowed by
    # the shared ambient-speech-gap gate the way flavor chatter is.
    assert entry["ambient"] is False


def test_game_loss_entry_trolls_and_is_not_idle_gated():
    entry = REACTIONS["game_loss"][0]
    assert entry["lines"] == GAME_LOSS_LINES
    assert entry["animation"] == "jump"
    assert entry["cooldown_s"] == 0
    assert response_for("game_loss", _ctx(status="thinking")) is not None
    assert entry["ambient"] is False


# -- gating logic -----------------------------------------------------------

def test_unknown_event_has_no_response():
    assert response_for("nonexistent_event", _ctx()) is None


def test_cooldown_blocks_repeated_firing():
    entry = REACTIONS["proximity"][0]
    now = 1000.0
    assert response_for("proximity", _ctx(now=now)) is not None
    assert response_for("proximity", _ctx(now=now + 300, last={"proximity": now})) is None  # within 600s
    # After the cooldown elapses, it fires again.
    assert response_for("proximity", _ctx(now=now + 601, last={"proximity": now})) is not None
    assert entry["cooldown_s"] == 600


def test_no_cooldown_entries_fire_every_time():
    assert response_for("double_click", _ctx()) is not None
    assert response_for("double_click", _ctx(now=1001.0, last={"double_click": 1000.0})) is not None


# -- condition predicates ---------------------------------------------------

def test_condition_met_always():
    assert condition_met("always", {}) is True
    assert condition_met(None, {}) is True


def test_condition_met_idle_and_not_dragging():
    assert condition_met("idle_and_not_dragging", {"status": "idle", "dragging": False}) is True
    assert condition_met("idle_and_not_dragging", {"status": "thinking", "dragging": False}) is False
    assert condition_met("idle_and_not_dragging", {"status": "idle", "dragging": True}) is False


def test_condition_met_music_ok():
    good = {"status": "idle", "dragging": False, "wandering": False, "dancing": False}
    assert condition_met("music_ok", good) is True
    for bad in ({"status": "listening"}, {"dragging": True}, {"wandering": True}, {"dancing": True}):
        merged = dict(good, **bad)
        assert condition_met("music_ok", merged) is False, f"music_ok should reject {bad}"


def test_ignored_entry_is_a_visible_sulk():
    """EMO-style: being genuinely ignored (affection's multi-day grace decay
    actually applying) gets a physical reaction, not just a quieter mood
    number nobody sees."""
    entry = REACTIONS["ignored"][0]
    assert entry["lines"] == SULK_LINES
    assert entry["animation"] == "sulk"
    assert entry["cooldown_s"] == 3600
    assert response_for("ignored", _ctx()) is not None
    assert response_for("ignored", _ctx(status="listening")) is None
    assert response_for("ignored", _ctx(dragging=True)) is None


def test_ignored_entry_cooldown_blocks_repeats_within_an_hour():
    now = 1000.0
    assert response_for("ignored", _ctx(now=now, last={"ignored": now - 100})) is None
    assert response_for("ignored", _ctx(now=now, last={"ignored": now - 3601})) is not None


def test_petted_entry_reacts_every_time_with_a_short_cooldown():
    entry = REACTIONS["petted"][0]
    assert entry["lines"] == PETTED_LINES
    assert entry["animation"] == "jump"
    assert entry["cooldown_s"] == 2
    assert response_for("petted", _ctx()) is not None
    # No status/dragging gate -- petting can happen mid-hold.
    assert response_for("petted", _ctx(status="listening", dragging=True)) is not None


def test_petted_entry_cooldown_blocks_rapid_repeats():
    now = 1000.0
    assert response_for("petted", _ctx(now=now, last={"petted": now - 1})) is None
    assert response_for("petted", _ctx(now=now, last={"petted": now - 3})) is not None


def test_run_away_and_sit_beside_entries():
    run_entry = REACTIONS["run_away"][0]
    assert run_entry["lines"] == RUN_AWAY_LINES
    assert response_for("run_away", _ctx()) is not None

    sit_entry = REACTIONS["sit_beside"][0]
    assert sit_entry["lines"] == SIT_BESIDE_LINES
    assert response_for("sit_beside", _ctx()) is not None


def test_chase_start_and_chase_caught_entries():
    start_entry = REACTIONS["chase_start"][0]
    assert start_entry["lines"] == CHASE_START_LINES
    assert response_for("chase_start", _ctx()) is not None

    caught_entry = REACTIONS["chase_caught"][0]
    assert caught_entry["lines"] == GOTCHA_LINES
    assert caught_entry["animation"] == "jump"  # pounce -- reuses the click/petted bounce, no new animation code
    assert response_for("chase_caught", _ctx()) is not None


def test_welcomed_back_entry_greets_on_unlock_wake_or_idle_return():
    entry = REACTIONS["welcomed_back"][0]
    assert entry["lines"] == WELCOME_BACK_LINES
    assert entry["animation"] == "jump"
    assert entry["cooldown_s"] == 600  # M8: was 60
    assert response_for("welcomed_back", _ctx()) is not None
    assert response_for("welcomed_back", _ctx(status="listening")) is None
    assert response_for("welcomed_back", _ctx(dragging=True)) is None


def test_welcomed_back_cooldown_collapses_unlock_and_wake_into_one_greeting():
    now = 1000.0
    assert response_for("welcomed_back", _ctx(now=now, last={"welcomed_back": now - 1})) is None
    assert response_for("welcomed_back", _ctx(now=now, last={"welcomed_back": now - 61})) is None  # M8: 600s now
    assert response_for("welcomed_back", _ctx(now=now, last={"welcomed_back": now - 601})) is not None


def test_build_success_entry_cheers():
    entry = REACTIONS["build_success"][0]
    assert entry["lines"] == BUILD_SUCCESS_LINES
    assert entry["animation"] == "jump"
    assert response_for("build_success", _ctx()) is not None
    # Not idle-gated -- a build finishing interrupts a wander.
    assert response_for("build_success", _ctx(wandering=True)) is not None


def test_build_failure_entry_looks_disappointed():
    entry = REACTIONS["build_failure"][0]
    assert entry["lines"] == BUILD_FAILURE_LINES
    assert entry["animation"] == "sulk"
    assert response_for("build_failure", _ctx()) is not None


def test_download_completed_entry_uses_prefix_and_payload_text():
    entry = REACTIONS["download_completed"][0]
    assert entry["prefix"] == DOWNLOAD_COMPLETED_PREFIX
    assert response_for("download_completed", _ctx()) is not None
    assert response_for("download_completed", _ctx(status="listening")) is None


def test_weather_reaction_entries():
    for event, lines in (
        ("weather_rain", WEATHER_RAIN_LINES),
        ("weather_snow", WEATHER_SNOW_LINES),
        ("weather_sunny", WEATHER_SUNNY_LINES),
    ):
        entry = REACTIONS[event][0]
        assert entry["lines"] == lines
        assert entry["cooldown_s"] == 1800
        assert response_for(event, _ctx()) is not None
        assert response_for(event, _ctx(status="listening")) is None


def test_reaction_rows_are_lists():
    # The table shape is event_name -> list of entries (first match wins).
    for event, rows in REACTIONS.items():
        assert isinstance(rows, list) and rows
        assert isinstance(rows[0], dict)



def test_moving_a_window_stumbles_without_a_line():
    """M8: "Careful with that window!" was the most repeated unprompted line
    in the first real-use journal; the stumble animation stays."""
    entry = REACTIONS["window_moved"][0]
    assert "lines" not in entry and entry["animation"] in ("stumble", "slide")


def test_falling_lands_with_landing_animation():
    entry = REACTIONS["fell"][0]
    assert entry["animation"] == "landing"
    assert entry["mood"] == "shocked"

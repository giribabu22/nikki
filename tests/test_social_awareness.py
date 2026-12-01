"""Tests for nikki/ai/social_awareness.py -- Phase 8 (Character 2.0 plan)
interaction policy."""
from nikki.ai import social_awareness


def test_classify_activity_meeting_wins_over_everything():
    assert social_awareness.classify_activity("coding", hour=14, meeting_active=True) == social_awareness.MEETING


def test_classify_activity_os_idle_is_away():
    assert social_awareness.classify_activity("normal", hour=14, os_idle=True) == social_awareness.AWAY


def test_classify_activity_os_idle_wins_over_focus_mode():
    assert social_awareness.classify_activity("coding", hour=14, os_idle=True) == social_awareness.AWAY


def test_classify_activity_fullscreen_is_gaming():
    assert social_awareness.classify_activity("fullscreen", hour=14) == social_awareness.GAMING


def test_classify_activity_video_is_watching():
    assert social_awareness.classify_activity("video", hour=14) == social_awareness.WATCHING


def test_classify_activity_music_is_music():
    assert social_awareness.classify_activity("music", hour=14) == social_awareness.MUSIC


def test_classify_activity_coding_is_working():
    assert social_awareness.classify_activity("coding", hour=14) == social_awareness.WORKING


def test_classify_activity_normal_daytime_is_focused():
    assert social_awareness.classify_activity("normal", hour=14) == social_awareness.FOCUSED


def test_classify_activity_normal_late_night_is_late_night():
    assert social_awareness.classify_activity("normal", hour=2) == social_awareness.LATE_NIGHT


def test_classify_activity_late_night_boundary():
    assert social_awareness.classify_activity("normal", hour=5) == social_awareness.LATE_NIGHT
    assert social_awareness.classify_activity("normal", hour=6) == social_awareness.FOCUSED


def test_policy_for_meeting_is_quiet():
    assert social_awareness.policy_for(social_awareness.MEETING) == social_awareness.QUIET


def test_policy_for_gaming_is_quiet():
    assert social_awareness.policy_for(social_awareness.GAMING) == social_awareness.QUIET


def test_policy_for_working_is_suppressed():
    assert social_awareness.policy_for(social_awareness.WORKING) == social_awareness.SUPPRESSED


def test_policy_for_idle_is_engaged():
    assert social_awareness.policy_for(social_awareness.IDLE) == social_awareness.ENGAGED


def test_policy_for_away_is_engaged():
    assert social_awareness.policy_for(social_awareness.AWAY) == social_awareness.ENGAGED


def test_policy_for_unknown_category_defaults_to_subtle():
    assert social_awareness.policy_for("NOT_A_REAL_CATEGORY") == social_awareness.SUBTLE


def test_allows_ambient_false_only_for_quiet_tier():
    assert social_awareness.allows_ambient(social_awareness.MEETING) is False
    assert social_awareness.allows_ambient(social_awareness.GAMING) is False
    assert social_awareness.allows_ambient(social_awareness.WORKING) is True
    assert social_awareness.allows_ambient(social_awareness.IDLE) is True


def test_allows_chatter_false_for_quiet_and_suppressed():
    assert social_awareness.allows_chatter("fullscreen", hour=14) is False  # GAMING -> QUIET
    assert social_awareness.allows_chatter("coding", hour=14) is False  # WORKING -> SUPPRESSED


def test_allows_chatter_true_for_subtle_and_engaged():
    assert social_awareness.allows_chatter("normal", hour=14) is True  # FOCUSED -> SUBTLE
    assert social_awareness.allows_chatter("normal", hour=14, os_idle=True) is True  # AWAY -> ENGAGED


def test_quip_interval_multiplier_shorter_when_engaged_than_subtle():
    engaged = social_awareness.quip_interval_multiplier(social_awareness.AWAY)
    subtle = social_awareness.quip_interval_multiplier(social_awareness.FOCUSED)
    assert engaged < subtle


def test_quip_interval_multiplier_longer_when_suppressed():
    suppressed = social_awareness.quip_interval_multiplier(social_awareness.WORKING)
    subtle = social_awareness.quip_interval_multiplier(social_awareness.FOCUSED)
    assert suppressed > subtle


def test_every_category_has_a_policy_entry():
    for category in (
        social_awareness.WORKING,
        social_awareness.GAMING,
        social_awareness.WATCHING,
        social_awareness.MEETING,
        social_awareness.MUSIC,
        social_awareness.READING,
        social_awareness.BROWSING,
        social_awareness.IDLE,
        social_awareness.AWAY,
        social_awareness.FOCUSED,
        social_awareness.RELAXING,
        social_awareness.LATE_NIGHT,
        social_awareness.BUSY,
    ):
        assert social_awareness.policy_for(category) in (
            social_awareness.QUIET,
            social_awareness.SUPPRESSED,
            social_awareness.SUBTLE,
            social_awareness.ENGAGED,
        )

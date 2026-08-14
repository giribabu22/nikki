"""Tests for nikki/animation_registry.py -- Phase 12 (Character 2.0 plan)
animation catalog/audit. The key guarantee: every entry marked IMPLEMENTED
that references a sprites.py clip constant by name must resolve to a real
attribute on the sprites module right now, so this catalog can't silently
drift out of sync with the actual sprite sheet (e.g. a manifest change
that drops a row)."""
import re

from nikki import animation_registry, sprites
from nikki.animation_registry import ANIMATION_REGISTRY, IMPLEMENTED, NOT_IMPLEMENTED

_SPRITES_TOKEN_RE = re.compile(r"sprites\.([A-Z_]+)")


def test_every_entry_has_a_valid_status():
    for entry in ANIMATION_REGISTRY:
        assert entry.status in (IMPLEMENTED, NOT_IMPLEMENTED), entry.name


def test_every_entry_has_a_group_and_name():
    for entry in ANIMATION_REGISTRY:
        assert entry.group in ("emotion", "social", "physical", "environment")
        assert entry.name


def test_implemented_entries_have_a_mechanism_and_not_implemented_entries_dont():
    for entry in ANIMATION_REGISTRY:
        if entry.status == IMPLEMENTED:
            assert entry.mechanism, entry.name
        else:
            assert entry.mechanism == "", entry.name


def test_not_implemented_entries_have_an_explanatory_note():
    for entry in animation_registry.gaps():
        assert entry.note, entry.name


def test_every_sprites_clip_referenced_by_an_implemented_entry_exists():
    """The real regression guard: every "sprites.XXX" token named in an
    IMPLEMENTED entry's mechanism must be a real attribute of the sprites
    module (a list, possibly empty for a generated-skin-only clip like
    GRUMPY on the built-in sheet -- existence is what's being audited
    here, not non-emptiness, since that's legitimately skin-dependent)."""
    for entry in animation_registry.implemented():
        for clip_name in _SPRITES_TOKEN_RE.findall(entry.mechanism):
            assert hasattr(sprites, clip_name), f"{entry.name}: sprites.{clip_name} doesn't exist"


def test_entry_for_known_and_unknown_name():
    assert animation_registry.entry_for("celebrate") is not None
    assert animation_registry.entry_for("not_a_real_animation") is None


def test_by_group_returns_only_that_group():
    for entry in animation_registry.by_group("physical"):
        assert entry.group == "physical"


def test_implemented_and_gaps_partition_the_registry():
    implemented = animation_registry.implemented()
    gaps = animation_registry.gaps()
    assert len(implemented) + len(gaps) == len(ANIMATION_REGISTRY)
    assert set(e.name for e in implemented).isdisjoint(e.name for e in gaps)


def test_registry_covers_every_group_from_the_plan():
    groups = {e.group for e in ANIMATION_REGISTRY}
    assert groups == {"emotion", "social", "physical", "environment"}

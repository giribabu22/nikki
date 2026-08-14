"""Tests for nikki/appearance.py -- persisted appearance preferences
(manual accessory, size, walking speed)."""
import json

from nikki.appearance import ACCESSORIES, SIZE_SCALES, SPEED_SCALES, Appearance


def test_defaults_when_no_file(tmp_path):
    a = Appearance(path=tmp_path / "appearance.json")
    assert a.accessory is None
    assert a.size_name == "normal"
    assert a.speed_name == "normal"
    assert a.size_scale == 1.0
    assert a.speed_scale == 1.0


def test_set_accessory_persists(tmp_path):
    path = tmp_path / "appearance.json"
    a = Appearance(path=path)
    a.set_accessory("hat")
    assert a.accessory == "hat"
    b = Appearance(path=path)
    assert b.accessory == "hat"


def test_set_size_and_speed_persist(tmp_path):
    path = tmp_path / "appearance.json"
    a = Appearance(path=path)
    a.set_size("large")
    a.set_speed("slow")
    assert a.size_scale == SIZE_SCALES["large"]
    assert a.speed_scale == SPEED_SCALES["slow"]
    b = Appearance(path=path)
    assert b.size_name == "large"
    assert b.speed_name == "slow"


def test_invalid_values_are_rejected_not_saved(tmp_path):
    path = tmp_path / "appearance.json"
    a = Appearance(path=path)
    a.set_accessory("nonexistent")
    a.set_size("huge")
    a.set_speed("ludicrous")
    assert a.accessory is None
    assert a.size_name == "normal"
    assert a.speed_name == "normal"


def test_corrupt_stored_values_fall_back_to_defaults(tmp_path):
    path = tmp_path / "appearance.json"
    path.write_text(json.dumps({"accessory": "top-hat-from-a-removed-build", "size": "xl", "speed": "warp"}))
    a = Appearance(path=path)
    assert a.accessory is None
    assert a.size_name == "normal"
    assert a.speed_name == "normal"


def test_none_is_a_valid_accessory_choice(tmp_path):
    path = tmp_path / "appearance.json"
    a = Appearance(path=path)
    a.set_accessory("bowtie")
    assert a.accessory == "bowtie"
    a.set_accessory(None)
    assert a.accessory is None


def test_accessories_tuple_shape():
    assert None in ACCESSORIES
    assert "hat" in ACCESSORIES
    assert "bowtie" in ACCESSORIES

import re
from pathlib import Path

import pytest

from nikki.core import settings

ROOT = Path(__file__).resolve().parent.parent
_QUOTED = re.compile(r"[\"'](NIKKI_[A-Z0-9_]+)[\"']")


def _keystore_only() -> set[str]:
    from nikki.api.auth import TOKEN_KEY

    return {TOKEN_KEY}


def _test_only_or_phase_settings() -> set[str]:
    """Settings read in test suites (e.g. NIKKI_LIVE_E2E) or sibling Phase 5/6 modules."""
    return {
        "NIKKI_AGENT_SANDBOX",
        "NIKKI_SANDBOX_IMAGE",
        "NIKKI_COMMS_ENABLED",
        "NIKKI_LIVE_E2E",
    }


def _names_used_in_code() -> set[str]:
    found = set()
    for path in (ROOT / "nikki").rglob("*.py"):
        found.update(_QUOTED.findall(path.read_text(encoding="utf-8", errors="ignore")))
    return found


def test_every_setting_the_code_reads_is_registered():
    missing = sorted(_names_used_in_code() - set(settings.SETTINGS) - _keystore_only())
    assert not missing, f"add to nikki/core/settings.py: {missing}"


def test_no_registered_setting_is_dead():
    unused = sorted(set(settings.SETTINGS) - _names_used_in_code() - _test_only_or_phase_settings())
    assert not unused, f"nothing reads these any more: {unused}"


def test_phase5_and_6_settings_registered():
    expected = {
        "NIKKI_PROJECTS_DIR": ("str", None),
        "NIKKI_WORKSPACE_ROOT": ("str", None),
        "NIKKI_LOCAL_API": ("bool", True),
        "NIKKI_LOCAL_API_PORT": ("int", 8765),
        "NIKKI_MEMORY_SQLITE": ("bool", True),
        "NIKKI_WAKE_WORD": ("str", "false"),
        "NIKKI_AGENT_SANDBOX": ("str", "local"),
        "NIKKI_SANDBOX_IMAGE": ("str", ""),
        "NIKKI_AGENT_DOCKER_PROXY": ("str", ""),
        "NIKKI_COMMS_ENABLED": ("bool", False),
        "NIKKI_OCR_ALLOW_PYTEST": ("bool", False),
        "NIKKI_LIVE_E2E": ("bool", False),
    }
    for name, (kind, default) in expected.items():
        spec = settings.SETTINGS[name]
        assert spec.kind == kind
        assert spec.default == default


def test_typed_getters(monkeypatch):
    monkeypatch.delenv("NIKKI_PROACTIVE_VISION", raising=False)
    assert settings.get_bool("NIKKI_PROACTIVE_VISION") is False
    monkeypatch.setenv("NIKKI_PROACTIVE_VISION", "TRUE")
    assert settings.get_bool("NIKKI_PROACTIVE_VISION") is True
    monkeypatch.setenv("NIKKI_CAMERA_FPS", "abc")
    assert settings.get_int("NIKKI_CAMERA_FPS") == 30
    monkeypatch.setenv("NIKKI_CAMERA_FPS", "15")
    assert settings.get_int("NIKKI_CAMERA_FPS") == 15
    monkeypatch.setenv("NIKKI_FACE_THRESHOLD", "")
    assert settings.get_float("NIKKI_FACE_THRESHOLD") == 70.0
    with pytest.raises(KeyError):
        settings.get_bool("NIKKI_NOT_A_SETTING")


def test_privacy_report_lists_what_is_on(monkeypatch):
    for s in settings.SETTINGS.values():
        monkeypatch.delenv(s.name, raising=False)
    assert not any("PROACTIVE_VISION" in line for line in settings.privacy_report())
    monkeypatch.setenv("NIKKI_PROACTIVE_VISION", "true")
    monkeypatch.setenv("NIKKI_LLM_API_KEY", "sk-secret-value")
    report = "\n".join(settings.privacy_report())
    assert "NIKKI_PROACTIVE_VISION" in report and "sends data off this PC" in report
    assert "sk-secret-value" not in report

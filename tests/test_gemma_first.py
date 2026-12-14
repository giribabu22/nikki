"""Gemma, the on-device brain, answers chat first when NIKKI_LLM_BACKEND=local;
SmolLM is then the fallback while it loads. Cloud and hybrid keep their order."""
from __future__ import annotations

from nikki.ai import local_brain, router, smol_brain


def _brains(monkeypatch, mode: str):
    monkeypatch.setenv("NIKKI_LLM_BACKEND", mode)
    monkeypatch.setattr(smol_brain, "ready", lambda: True)
    monkeypatch.setattr(smol_brain, "base_url", lambda: "http://127.0.0.1:11434/v1")
    monkeypatch.setattr(smol_brain, "model_id", lambda: "nikki-smollm2-360m")
    gemma = router.Endpoint("http://127.0.0.1:9379/v1", "gemma4-e2b", "local", True)
    cloud = router.Endpoint("https://api.example/v1", "cloud-pro", "k", False)
    return [e.model for e in router.endpoints_for("chat", other_endpoints=[gemma, cloud])]


def test_gemma_answers_first_when_the_on_device_brain_is_on(monkeypatch):
    assert local_brain.mode() == "cloud"
    assert _brains(monkeypatch, "local") == ["gemma4-e2b", "nikki-smollm2-360m", "cloud-pro"]


def test_smollm_still_leads_in_cloud_and_hybrid_mode(monkeypatch):
    assert _brains(monkeypatch, "cloud") == ["nikki-smollm2-360m", "gemma4-e2b", "cloud-pro"]
    assert _brains(monkeypatch, "hybrid") == ["nikki-smollm2-360m", "gemma4-e2b", "cloud-pro"]

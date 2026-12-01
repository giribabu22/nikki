"""The real embedding model behind recall (nikki/mind/embed_model.py).
Logic is tested with fakes; one integration test runs the actual model when
it has been fetched (scripts/fetch_embed_model.py) and is skipped otherwise."""
from types import SimpleNamespace

import numpy as np
import pytest

from nikki.ai.semantic_memory import SemanticMemoryStore
from nikki.mind import embed, embed_model, recall


@pytest.fixture(autouse=True)
def _restore_embedder(monkeypatch):
    monkeypatch.setattr(embed, "_custom", None)
    monkeypatch.setattr(embed, "_custom_floor", None)
    monkeypatch.setattr(embed_model, "_loaded", None)
    monkeypatch.setattr(embed_model, "_failed", False)
    monkeypatch.setattr(embed_model, "_started", False)


def test_floor_follows_the_embedder():
    assert embed.floor() == embed.HASHED_FLOOR
    embed.set_embedder(lambda t: np.array([1.0, 0.0]), floor=0.25)
    assert embed.floor() == 0.25
    embed.set_embedder(lambda t: np.array([1.0, 0.0]))  # a model that gave no floor
    assert embed.floor() == embed.HASHED_FLOOR


def test_off_never_starts_a_loader(monkeypatch):
    monkeypatch.setenv("NIKKI_EMBED_MODEL", "off")
    monkeypatch.setattr(embed_model.threading, "Thread", lambda *a, **k: pytest.fail("loader started"))
    embed_model.ensure_background()


def test_auto_starts_one_loader_only(monkeypatch):
    started = []

    class _T:
        def __init__(self, target=None, **_k):
            started.append(target)

        def start(self):
            pass

    monkeypatch.setenv("NIKKI_EMBED_MODEL", "auto")
    monkeypatch.setattr(embed_model.threading, "Thread", _T)
    embed_model.ensure_background()
    embed_model.ensure_background()
    assert started == [embed_model.install]


def test_a_missing_model_changes_nothing(monkeypatch):
    monkeypatch.setattr(embed_model, "_snapshot", lambda: None)
    assert embed_model.available() is False
    assert embed_model.install() is False
    assert embed._custom is None


def test_recall_finds_a_synonym_with_a_semantic_model(tmp_path, monkeypatch):
    vectors = {"car": [1.0, 0.0], "vehicle": [0.9, 0.436], "biryani": [0.0, 1.0]}  # matched by substring

    def fake(text):
        return np.array(next((v for k, v in vectors.items() if k in text.lower()), [0.0, 0.0]))

    embed.set_embedder(fake, floor=0.25)
    monkeypatch.setenv("NIKKI_EMBED_RECALL", "true")
    monkeypatch.setenv("NIKKI_EMBED_MODEL", "off")
    memory = SemanticMemoryStore(tmp_path / "m.json")
    memory.remember("commute", "I drive a vehicle to work")
    memory.remember("food", "likes biryani")
    state = SimpleNamespace(semantic_memory=memory)
    found = [r.text for r in recall.recall(state, "car")]
    assert any("vehicle" in t for t in found)
    assert not any("biryani" in t for t in found)


def _cached() -> bool:
    return embed_model._snapshot() is not None


@pytest.mark.skipif(not _cached(), reason="run scripts/fetch_embed_model.py to enable")
def test_the_real_model_knows_synonyms_and_unrelated_words():
    assert embed_model.install() is True
    assert embed.similarity("car", "I drive a vehicle to work") > 0.4
    assert embed.similarity("my favourite food", "likes biryani and dosa") > embed.floor()
    assert embed.similarity("zebra", "works on: the planner module") < embed.floor()
    assert embed.similarity("same text", "same text") == pytest.approx(1.0, abs=1e-5)


def test_a_cache_with_only_the_old_torch_weights_is_not_fetched(tmp_path, monkeypatch):
    import huggingface_hub

    (tmp_path / "tokenizer.json").write_text("{}")
    (tmp_path / "model.safetensors").write_bytes(b"")  # what an older Nikki fetched
    monkeypatch.setattr(huggingface_hub, "snapshot_download", lambda *a, **k: str(tmp_path))
    assert embed_model._snapshot() is None
    (tmp_path / "onnx").mkdir()
    (tmp_path / "onnx" / "model.onnx").write_bytes(b"")
    assert embed_model._snapshot() == str(tmp_path)


@pytest.mark.skipif(not _cached(), reason="run scripts/fetch_embed_model.py to enable")
def test_the_real_model_loads_without_torch():
    import subprocess
    import sys

    code = (
        "import sys; from nikki.mind import embed_model, embed;"
        "assert embed_model.install();"
        "print(round(embed.similarity('car', 'I drive a vehicle to work'), 3),"
        " [m for m in ('torch', 'transformers') if m in sys.modules])"
    )
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=120)
    assert out.returncode == 0, out.stderr
    assert out.stdout.strip().endswith("[]"), out.stdout


def test_a_low_memory_machine_skips_the_model_unless_asked(monkeypatch):
    from nikki.core import resources

    monkeypatch.delenv("NIKKI_EMBED_MODEL", raising=False)
    for forced, expected in (("low", "off"), ("balanced", "auto"), ("high", "auto")):
        resources.profile.cache_clear()
        monkeypatch.setenv("NIKKI_PERFORMANCE_PROFILE", forced)
        assert embed_model._mode() == expected
    resources.profile.cache_clear()
    monkeypatch.setenv("NIKKI_PERFORMANCE_PROFILE", "low")
    monkeypatch.setenv("NIKKI_EMBED_MODEL", "on")  # an explicit choice wins
    assert embed_model._mode() == "on"
    resources.profile.cache_clear()

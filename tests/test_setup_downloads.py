"""Setup's download queue: "ready" means the files are on disk, progress is the
bytes that arrived, and pausing, failing and restarting lose nothing."""
from __future__ import annotations

import hashlib
import json
import threading

import pytest

from nikki.ai import brain_download, local_brain
from nikki.core import fetch, model_downloader, packs, setup_downloads as sd
from nikki.interaction import speech_model, stt
from nikki.mind import embed_model


def _queue(tmp_path, fetcher, have=None):
    have = set() if have is None else have
    return sd.Downloads(fetcher, lambda key: key in have, tmp_path / "queue.json"), have


def test_ready_needs_the_files_not_just_a_finished_call(tmp_path):
    downloads, _have = _queue(tmp_path, lambda key, on_bytes: on_bytes(10, 10))
    downloads.start(["voice"])
    assert downloads.wait(5)
    assert downloads.snapshot()["voice"].status == sd.ERROR


def test_items_download_in_turn_and_a_failure_does_not_stop_the_rest(tmp_path):
    have, results = set(), []

    def fetcher(key, on_bytes):
        if key == "speech":
            raise fetch.DownloadError("couldn't download model.bin: connection reset")
        on_bytes(50, 100)
        have.add(key)

    downloads, _ = _queue(tmp_path, fetcher, have)
    downloads.on_result = lambda *a: results.append(a)
    downloads.start(["voice", "speech", "memory"])
    assert downloads.wait(5)
    status = {k: p.status for k, p in downloads.snapshot().items()}
    assert status == {"voice": sd.READY, "speech": sd.ERROR, "memory": sd.READY}
    assert "internet" in downloads.snapshot()["speech"].error
    assert [r[:2] for r in results] == [("voice", True), ("speech", False), ("memory", True)]
    assert json.loads((tmp_path / "queue.json").read_text()) == {"wanted": []}


def test_pause_stops_at_the_next_bytes_and_resume_carries_on(tmp_path):
    have, reached, go = set(), threading.Event(), threading.Event()

    def fetcher(key, on_bytes):
        on_bytes(40, 100)
        if not go.is_set():
            reached.set()
            go.wait(5)
        on_bytes(41, 100)
        have.add(key)

    downloads, _ = _queue(tmp_path, fetcher, have)
    downloads.start(["voice", "memory"])
    assert reached.wait(5)
    downloads.pause()
    go.set()
    assert downloads.wait(5)
    paused = downloads.snapshot()
    assert paused["voice"].status == paused["memory"].status == sd.PAUSED and paused["voice"].done == 40
    downloads.resume()
    assert downloads.wait(5)
    assert have == {"voice", "memory"} and not downloads.busy()


def test_what_was_wanted_when_nikki_closed_carries_on_next_time(tmp_path):
    (tmp_path / "queue.json").write_text(json.dumps({"wanted": ["voice", "memory", "bogus"]}))
    have = {"voice"}
    downloads, _ = _queue(tmp_path, lambda key, _b: have.add(key), have)
    assert downloads.resume_from_last_time() == ["memory"]
    assert downloads.wait(5) and have == {"voice", "memory"}


def test_a_cancelled_file_keeps_its_partial_for_resuming(monkeypatch, tmp_path):
    class Resp:
        status_code, headers = 200, {"content-length": "30"}
        __enter__ = lambda self: self
        __exit__ = lambda self, *a: False
        raise_for_status = lambda self: None
        iter_content = lambda self, chunk_size: iter([b"a" * 10] * 3)

    import requests

    monkeypatch.setattr(requests, "get", lambda *a, **k: Resp())

    def stop(done, _total):
        if done >= 20:
            raise fetch.DownloadCancelled

    with pytest.raises(fetch.DownloadCancelled):
        fetch.download_file("https://x/f", tmp_path / "f", progress=stop, sleep=lambda s: pytest.fail("retried"))
    assert not (tmp_path / "f").exists() and (tmp_path / "f.part").stat().st_size == 20


def test_speech_model_counts_only_when_every_file_is_whole(monkeypatch, tmp_path):
    monkeypatch.setattr(speech_model.config, "DATA_DIR", tmp_path)
    files = {"model.bin": b"m" * 500, "config.json": b"{}", "vocabulary.txt": b"a"}
    listing = [{"rfilename": n, "size": len(b), "lfs": {"sha256": hashlib.sha256(b).hexdigest()} if n == "model.bin" else None}
               for n, b in files.items()]
    monkeypatch.setattr(speech_model, "_repo", lambda name: "org/demo")
    monkeypatch.setattr(speech_model, "_listing", lambda repo: ("abc123", listing))
    seen, urls = [], []

    def fake(url, dest, sha256=None, progress=None, **_k):
        body = files[url.rsplit("/", 1)[1]]
        urls.append(url)
        assert sha256 is None or hashlib.sha256(body).hexdigest() == sha256
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(body)
        progress(len(body), len(body))

    monkeypatch.setattr(speech_model, "download_file", fake)
    assert speech_model.source("demo-model") == "demo-model"
    path = speech_model.download(lambda done, total: seen.append((done, total)), "demo-model")
    assert speech_model.source("demo-model") == path and seen[-1] == (503, 503)
    assert all("/resolve/abc123/" in url for url in urls)
    (tmp_path / "models" / "whisper" / "demo-model" / "model.bin").write_bytes(b"short")
    assert speech_model.source("demo-model") == "demo-model"


def test_the_speech_button_downloads_even_when_google_is_the_default(monkeypatch):
    calls = []
    monkeypatch.setattr(stt, "STT_BACKEND", "google")
    monkeypatch.setattr(speech_model, "download", lambda on_bytes: calls.append(on_bytes(50, 100)))
    monkeypatch.setattr(model_downloader, "_mark_model_ready", lambda key: None)
    shown = []
    model_downloader._default_download_stt(lambda pct, msg: shown.append(pct))
    assert len(calls) == 1 and 50 in shown


def test_a_saved_ready_mark_without_the_files_is_not_ready(monkeypatch, tmp_path):
    state = tmp_path / "models_ready.json"
    state.write_text(json.dumps({"models": {"stt": "ready", "tts": "ready", "memory": "ready"}}))
    monkeypatch.setattr(model_downloader, "_files_on_disk", lambda key: key == "tts")
    statuses = model_downloader.ModelDownloader(state_path=state).statuses
    assert {k: v["status"] for k, v in statuses.items()} == {"stt": "pending", "tts": "ready", "memory": "pending"}


def test_memory_model_can_load_after_a_download_even_if_it_failed_before(monkeypatch, tmp_path):
    files = {"tokenizer.json": b"tok", "onnx/model.onnx": b"weights"}
    monkeypatch.setattr(embed_model, "MODEL_DIR", tmp_path)
    monkeypatch.setattr(embed_model, "_PINNED",
                        {n: (len(b), hashlib.sha256(b).hexdigest()) for n, b in files.items()})
    monkeypatch.setattr(embed_model, "_failed", True)
    real = embed_model._snapshot
    monkeypatch.setattr(embed_model, "_snapshot", lambda: str(tmp_path) if embed_model._downloaded() else None)

    def fake(url, dest, sha256=None, progress=None, **_k):
        assert embed_model.REVISION in url
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(files[dest.relative_to(tmp_path).as_posix()])

    monkeypatch.setattr(fetch, "download_file", fake)
    assert embed_model.fetch() == str(tmp_path)
    assert embed_model.available() and real() == str(tmp_path)


def test_the_brain_download_is_pinned_and_checked(monkeypatch, tmp_path):
    got = {}
    monkeypatch.setattr(brain_download, "model_path", lambda: tmp_path / "model.litertlm")
    monkeypatch.setattr(packs, "download_mb", lambda name: 28)
    monkeypatch.setattr(packs, "install", lambda name, on_bytes: (on_bytes(28_000_000, 28_000_000), (True, ""))[1])
    monkeypatch.setattr(brain_download, "download_file", lambda url, dest, **k: got.update(url=url, **k))
    seen = []
    brain_download.download(lambda done, total: seen.append((done, total)))
    assert brain_download.REVISION in got["url"] and got["sha256"] == brain_download.SHA256
    got["progress"](1000, brain_download.SIZE)
    assert seen[-1] == (28_001_000, 28_000_000 + brain_download.SIZE)


@pytest.mark.parametrize(("other", "backend"), [(True, "hybrid"), (False, "local")])
def test_turning_the_brain_on_keeps_a_brain_you_already_use(monkeypatch, other, backend):
    from nikki.core import settings

    saved = {}
    monkeypatch.setattr(settings, "save", lambda name, value: saved.update({name: value}))
    monkeypatch.setattr(local_brain, "enabled", lambda: False)
    monkeypatch.setattr(local_brain, "start_in_background", lambda: True)
    monkeypatch.setattr(brain_download, "has_other_brain", lambda: other)
    brain_download.turn_on()
    assert saved["NIKKI_LLM_BACKEND"] == backend


def test_offline_hearing_steps_in_when_the_internet_is_down(monkeypatch):
    from types import SimpleNamespace

    def down(_audio):
        raise stt.sr.RequestError("offline")

    monkeypatch.setattr(stt, "STT_BACKEND", "google")
    monkeypatch.setattr(stt, "_google_hear", down)
    monkeypatch.setattr(stt, "_load_whisper", lambda: object())
    monkeypatch.setattr(stt, "_transcribe_whisper", lambda audio, model: "open notepad")
    audio = SimpleNamespace(frame_data=b"x")
    monkeypatch.setattr(speech_model, "local_path", lambda name=None: "C:/model")
    assert stt._transcribe(audio) == "open notepad"
    monkeypatch.setattr(speech_model, "local_path", lambda name=None: None)
    assert stt._transcribe(audio) is None and stt.last_status == "network"

import hashlib

import pytest
import requests

from nikki.core import deps_check, fetch, model_downloader

DATA = bytes(range(256)) * 40
SHA = hashlib.sha256(DATA).hexdigest()


class _Resp:
    def __init__(self, body, status=200, total=None, die_after=None):
        self.body, self.status_code, self.die_after = body, status, die_after
        self.headers = {"content-length": str(len(body) if total is None else total)}

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def raise_for_status(self):
        if self.status_code >= 400 and self.status_code != 416:
            raise requests.HTTPError(f"HTTP {self.status_code}")

    def iter_content(self, chunk_size):
        sent = 0
        for i in range(0, len(self.body), 1000):
            if self.die_after is not None and sent >= self.die_after:
                raise requests.ConnectionError("connection reset")
            piece = self.body[i:i + 1000]
            sent += len(piece)
            yield piece


def _server(monkeypatch, responses):
    seen = []

    def fake_get(url, stream, timeout, headers):
        seen.append(headers.get("Range"))
        return responses.pop(0)(headers)

    monkeypatch.setattr(requests, "get", fake_get)
    return seen


def test_a_dropped_connection_resumes_where_it_stopped(monkeypatch, tmp_path):
    def first(_h):
        return _Resp(DATA, die_after=4000)

    def second(h):
        start = int(h["Range"].split("=")[1].rstrip("-"))
        return _Resp(DATA[start:], status=206)

    seen = _server(monkeypatch, [first, second])
    dest = fetch.download_file("https://x/f.bin", tmp_path / "f.bin", sha256=SHA, sleep=lambda s: None)
    assert dest.read_bytes() == DATA
    assert seen == [None, "bytes=4000-"]
    assert not list(tmp_path.glob("*.part"))


def test_a_server_that_ignores_resume_restarts_cleanly(monkeypatch, tmp_path):
    _server(monkeypatch, [lambda h: _Resp(DATA, die_after=3000), lambda h: _Resp(DATA, status=200)])
    dest = fetch.download_file("https://x/f.bin", tmp_path / "f.bin", sha256=SHA, sleep=lambda s: None)
    assert dest.read_bytes() == DATA


def test_too_little_disk_space_refuses_before_downloading(monkeypatch, tmp_path):
    _server(monkeypatch, [lambda h: _Resp(DATA)])
    monkeypatch.setattr(fetch, "free_bytes", lambda p: 100)
    with pytest.raises(fetch.DownloadError, match="not enough disk space"):
        fetch.download_file("https://x/f.bin", tmp_path / "f.bin")
    assert list(tmp_path.iterdir()) == []


def test_a_bad_checksum_keeps_nothing(monkeypatch, tmp_path):
    _server(monkeypatch, [lambda h: _Resp(b"tampered")])
    with pytest.raises(fetch.DownloadError, match="checksum"):
        fetch.download_file("https://x/f.bin", tmp_path / "f.bin", sha256=SHA)
    assert list(tmp_path.iterdir()) == []


def test_after_every_retry_fails_the_partial_file_is_kept_for_next_time(monkeypatch, tmp_path):
    _server(monkeypatch, [lambda h: _Resp(DATA, die_after=2000) for _ in range(3)])
    with pytest.raises(fetch.DownloadError, match="connection reset"):
        fetch.download_file("https://x/f.bin", tmp_path / "f.bin", retries=2, sleep=lambda s: None)
    assert not (tmp_path / "f.bin").exists()
    assert (tmp_path / "f.bin.part").stat().st_size > 0


def test_first_run_setup_also_fetches_memory():
    keys = [s.key for s in model_downloader.DEFAULT_MODELS]
    assert keys[:2] == ["stt", "tts"] and "memory" in keys
    optional = {s.key for s in model_downloader.DEFAULT_MODELS if not s.required}
    assert "memory" in optional and set(keys) == set(model_downloader._DEFAULT_FETCHERS)


def test_checker_reports_and_fixes_what_is_missing(monkeypatch):
    fixed = []
    checks = [
        deps_check.Check("Voice", deps_check.MISSING, "340 MB", fix=lambda: fixed.append("voice")),
        deps_check.Check("Browser", deps_check.OK, "Edge"),
        deps_check.Check("Memory", deps_check.MISSING, "90 MB", required=False, fix=lambda: 1 / 0),
    ]
    lines = []
    assert deps_check.report(checks, log=lines.append) == 1
    deps_check.fix_missing(checks, log=lambda m: None)
    assert fixed == ["voice"]
    assert checks[0].status == deps_check.OK
    assert checks[2].status == deps_check.FAIL and "division by zero" in checks[2].detail
    assert deps_check.report(checks, log=lines.append) == 0


def test_a_crashing_check_is_reported_not_raised(monkeypatch):
    def boom():
        raise OSError("disk gone")

    monkeypatch.setattr(deps_check, "CHECKS", (boom,))
    [result] = deps_check.run_checks(online=False)
    assert result.status == deps_check.FAIL and "disk gone" in result.detail


def test_every_download_source_is_checked(monkeypatch, network_lookup_permission):
    asked = []
    results = deps_check.check_sources(head=lambda url: asked.append(url) or 200)
    assert all(r.status == deps_check.OK for r in results)
    joined = " ".join(asked)
    for part in ("kokoro-onnx", "faster-whisper", "all-MiniLM-L6-v2", "pypi.org"):
        assert part in joined
    failing = deps_check.check_sources(head=lambda url: 404)
    assert all(r.status == deps_check.FAIL for r in failing)

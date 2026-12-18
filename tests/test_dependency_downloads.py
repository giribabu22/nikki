import hashlib
import subprocess

import pytest
import requests

from nikki.core import browser_install, deps_check, fetch, model_downloader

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


def test_chromium_is_left_alone_when_it_is_there(tmp_path):
    exe = tmp_path / "chrome.exe"
    exe.write_bytes(b"x")
    ran = []
    assert browser_install.ensure_chromium(exe, run=lambda *a, **k: ran.append(a))
    assert ran == []


def test_missing_chromium_is_downloaded_with_playwrights_installer(monkeypatch, tmp_path):
    exe = tmp_path / "chromium-1148" / "chrome.exe"
    monkeypatch.setattr(browser_install, "_driver_command", lambda: ["node.exe", "cli.js"])
    ran = []

    def fake_run(cmd, **kw):
        ran.append(cmd)
        exe.parent.mkdir(parents=True)
        exe.write_bytes(b"x")
        return subprocess.CompletedProcess(cmd, 0, "", "")

    assert browser_install.ensure_chromium(exe, run=fake_run)
    assert ran == [["node.exe", "cli.js", "install", "chromium"]]


def test_a_failed_chromium_download_says_so(monkeypatch, tmp_path):
    monkeypatch.setattr(browser_install, "_driver_command", lambda: ["node.exe", "cli.js"])
    fail = lambda cmd, **kw: subprocess.CompletedProcess(cmd, 1, "", "Error: download failed")
    assert not browser_install.ensure_chromium(tmp_path / "chrome.exe", run=fail)
    ok, msg = browser_install.install_chromium(run=fail)
    assert not ok and "download failed" in msg


def test_the_bundled_browser_is_fetched_before_launch(monkeypatch):
    from nikki.automation import browser

    ensured, launched = [], []

    class _Chromium:
        executable_path = "C:/pw/chrome.exe"

        def launch_persistent_context(self, **opts):
            launched.append(opts)
            return "ctx"

    pw = type("PW", (), {"chromium": _Chromium()})()
    monkeypatch.setattr(browser_install, "ensure_chromium", lambda path: ensured.append(path) or True)
    assert browser._launch(pw, None) == "ctx"
    assert ensured == ["C:/pw/chrome.exe"]
    browser._launch(pw, "msedge")
    assert ensured == ["C:/pw/chrome.exe"] and launched[-1]["channel"] == "msedge"


def test_first_run_setup_also_fetches_memory_and_brain():
    keys = [s.key for s in model_downloader.DEFAULT_MODELS]
    assert keys[:2] == ["stt", "tts"] and {"memory", "brain"} <= set(keys)
    optional = {s.key for s in model_downloader.DEFAULT_MODELS if not s.required}
    assert {"memory", "brain"} <= optional
    assert {"memory", "brain"} <= set(model_downloader._DEFAULT_FETCHERS)


def test_brain_row_fails_with_the_reason_when_smollm_isnt_ready(monkeypatch):
    from nikki.ai import smol_brain

    monkeypatch.setattr(smol_brain, "ensure", lambda progress=None: "smollm: couldn't install Ollama (offline)")
    monkeypatch.setattr(smol_brain, "ready", lambda: False)
    with pytest.raises(RuntimeError, match="couldn't install Ollama"):
        model_downloader._default_download_brain(lambda pct, msg: None)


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
    for part in ("kokoro-onnx", "faster-whisper", "all-MiniLM-L6-v2", "OllamaSetup.exe", "smollm2", "pypi.org"):
        assert part in joined
    failing = deps_check.check_sources(head=lambda url: 404)
    assert all(r.status == deps_check.FAIL for r in failing if "Playwright" not in r.name)

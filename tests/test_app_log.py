import logging

from nikki.core import app_log


def _cleanup():
    log = logging.getLogger("nikki")
    for h in list(log.handlers):
        if getattr(h, "_nikki_app_log", False):
            h.close()
            log.removeHandler(h)


def test_warnings_reach_the_file_and_info_does_not(tmp_path):
    _cleanup()
    path = tmp_path / "logs" / "nikki.log"
    try:
        app_log.setup(path)
        app_log.get("tts").info("chatty")
        app_log.get("tts").warning("worker restarted")
        for h in logging.getLogger("nikki").handlers:
            h.flush()
        text = path.read_text(encoding="utf-8")
        assert "worker restarted" in text and "nikki.tts" in text
        assert "chatty" not in text
    finally:
        _cleanup()


def test_setup_twice_adds_one_handler(tmp_path):
    _cleanup()
    try:
        app_log.setup(tmp_path / "a.log")
        app_log.setup(tmp_path / "a.log")
        ours = [h for h in logging.getLogger("nikki").handlers if getattr(h, "_nikki_app_log", False)]
        assert len(ours) == 1
    finally:
        _cleanup()


def test_unwritable_location_does_not_raise(tmp_path):
    _cleanup()
    blocker = tmp_path / "file"
    blocker.write_text("x")
    app_log.setup(blocker / "sub" / "nikki.log")
    _cleanup()


def test_report_error_prints_to_stderr_and_logs(tmp_path, capsys, monkeypatch):
    _cleanup()
    path = tmp_path / "nikki.log"
    monkeypatch.delenv("NIKKI_ERROR_PRINTS", raising=False)
    try:
        app_log.setup(path)
        app_log.report_error("agent.control:10", RuntimeError("boom sk-1234567890abcdef"))
        for h in logging.getLogger("nikki").handlers:
            h.flush()
        err = capsys.readouterr().err
        text = path.read_text(encoding="utf-8")
        assert "[Nikki ERROR] agent.control:10: RuntimeError:" in err
        assert "sk-1234567890abcdef" not in err
        assert "agent.control:10: RuntimeError:" in text
        assert "sk-1234567890abcdef" not in text
    finally:
        _cleanup()


def test_report_error_respects_quiet_env(tmp_path, capsys, monkeypatch):
    _cleanup()
    path = tmp_path / "nikki.log"
    monkeypatch.setenv("NIKKI_ERROR_PRINTS", "false")
    try:
        app_log.setup(path)
        app_log.report_error("ui.bubble:42", ValueError("bad value"))
        for h in logging.getLogger("nikki").handlers:
            h.flush()
        assert capsys.readouterr().err == ""
        assert "ui.bubble:42: ValueError: bad value" in path.read_text(encoding="utf-8")
    finally:
        _cleanup()


def test_step_log_off_by_default_and_on_with_env(capsys, monkeypatch):
    monkeypatch.delenv("NIKKI_STEP_LOG", raising=False)
    assert app_log.step_log_enabled() is False
    app_log.step_log("hidden line")
    assert capsys.readouterr().out == ""

    monkeypatch.setenv("NIKKI_STEP_LOG", "0")
    assert app_log.step_log_enabled() is False
    app_log.step_log("still hidden")
    assert capsys.readouterr().out == ""

    monkeypatch.setenv("NIKKI_STEP_LOG", "1")
    assert app_log.step_log_enabled() is True
    app_log.step_log("visible line")
    assert capsys.readouterr().out == "[Nikki STEP] visible line\n"


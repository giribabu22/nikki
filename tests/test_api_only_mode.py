import sys

from nikki import main as nikki_main


def test_api_only_flag_is_dispatched_before_the_gui(monkeypatch):
    called = []
    monkeypatch.setattr(sys, "argv", ["nikki", "--api-only"])
    monkeypatch.setattr(nikki_main, "_run_api_only", lambda: called.append(True) or 0)
    assert nikki_main._dispatch_headless_subprocess() == 0
    assert called == [True]


def test_without_the_flag_nothing_is_dispatched(monkeypatch):
    monkeypatch.setattr(sys, "argv", ["nikki"])
    assert nikki_main._dispatch_headless_subprocess() is None

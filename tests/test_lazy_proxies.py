from types import SimpleNamespace

import pytest

from nikki.interaction import system_control, tts
from nikki.perception import camera


def _proxies():
    cv = camera._LazyCV2()
    cv.__dict__["_real"] = SimpleNamespace(VideoCapture="real")
    sd = tts._LazySoundDevice()
    sd.__dict__["_real"] = SimpleNamespace(VideoCapture="real")
    pag = system_control._LazyPyAutoGUI()
    pag.__dict__["_real"] = SimpleNamespace(VideoCapture="real")
    return [cv, sd, pag]


@pytest.mark.parametrize("index", range(3))
def test_a_patch_undone_by_deleting_it_puts_the_real_value_back(index):
    proxy = _proxies()[index]
    proxy.VideoCapture = "fake"
    assert proxy.VideoCapture == "fake" and proxy.__dict__["_real"].VideoCapture == "fake"
    del proxy.VideoCapture
    assert proxy.VideoCapture == "real"


@pytest.mark.parametrize("index", range(3))
def test_monkeypatch_undo_restores_the_real_module(index):
    proxy = _proxies()[index]
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(proxy, "VideoCapture", "fake")
        assert proxy.VideoCapture == "fake"
    assert proxy.VideoCapture == "real"


def test_settings_still_reach_the_real_pyautogui():
    pag = _proxies()[2]
    pag.FAILSAFE = False
    assert pag.__dict__["_real"].FAILSAFE is False

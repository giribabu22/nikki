import threading

from nikki.interaction import audio_lock, stt


def test_creating_a_microphone_holds_the_audio_lock(monkeypatch):
    held = []

    class _Mic:
        def __init__(self, *args, **kwargs):
            def probe():
                free = audio_lock.LOCK.acquire(blocking=False)
                if free:
                    audio_lock.LOCK.release()
                held.append(not free)

            thread = threading.Thread(target=probe)
            thread.start()
            thread.join(5)

    monkeypatch.setattr(stt.sr, "Microphone", _Mic)
    for index in (None, 3):
        monkeypatch.setattr(stt, "_resolve_device", lambda index=index: index)
        stt._microphone()

    assert held == [True, True]

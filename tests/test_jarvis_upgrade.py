from __future__ import annotations
import socket, time
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
import pytest, requests
from nikki.ai import character, llm
from nikki.companion import info
from nikki.interaction import system_control, tts

def _recorder(monkeypatch):
    said = []
    monkeypatch.setattr(tts, 'say', lambda text, **kw: said.append(text))
    monkeypatch.setattr(tts, 'perform', lambda text, *a, **kw: said.append(text))
    monkeypatch.setattr(system_control, 'tts', tts)
    monkeypatch.setattr(info, 'tts', tts)
    return said

class _FakeResponse:
    def __init__(self, status_code=200, json_data=None, text=''):
        self.status_code = status_code
        self._json = json_data or {}
        self.text = text
    def raise_for_status(self):
        if self.status_code >= 400 and self.status_code != 404:
            raise requests.HTTPError(f'status {self.status_code}')
    def json(self): return self._json


# --- system_control: disk ---
class TestSayDiskStatus:
    def test_speaks_drive_info(self, monkeypatch):
        said = _recorder(monkeypatch)
        fake_partition = SimpleNamespace(mountpoint='C:\\', device='C:\\', fstype='NTFS')
        fake_usage = SimpleNamespace(free=50*1024**3, total=256*1024**3, percent=80.0)
        monkeypatch.setattr(system_control.psutil, 'disk_partitions', lambda all: [fake_partition])
        monkeypatch.setattr(system_control.psutil, 'disk_usage', lambda mp: fake_usage)
        system_control.say_disk_status()
        assert said and '50' in said[0] and '256' in said[0]
    def test_no_partitions_speaks_error(self, monkeypatch):
        said = _recorder(monkeypatch)
        monkeypatch.setattr(system_control.psutil, 'disk_partitions', lambda all: [])
        system_control.say_disk_status()
        assert 'couldn' in said[0].lower()

# --- system_control: network ---
class TestSayNetworkStatus:
    def test_online(self, monkeypatch):
        said = _recorder(monkeypatch)
        class _FC:
            def __enter__(self): return self
            def __exit__(self, *a): pass
        monkeypatch.setattr(system_control.socket, 'create_connection', lambda *a, **kw: _FC())
        system_control.say_network_status()
        assert 'online' in said[0].lower()
    def test_offline(self, monkeypatch):
        said = _recorder(monkeypatch)
        monkeypatch.setattr(system_control.socket, 'create_connection', lambda *a, **kw: (_ for _ in ()).throw(OSError()))
        system_control.say_network_status()
        assert said

# --- system_control: uptime ---
class TestSayUptime:
    def test_hours_and_minutes(self, monkeypatch):
        said = _recorder(monkeypatch)
        now_ts = time.time()
        monkeypatch.setattr(system_control.psutil, 'boot_time', lambda: now_ts - (2*3600+15*60))
        system_control.say_uptime()
        assert '2 hour' in said[0].lower() and '15 minute' in said[0].lower()

# --- info: who_is trim ---
class TestWhoIsTrim:
    def test_trimmed_to_two_sentences(self, monkeypatch):
        said = []
        monkeypatch.setattr(tts, 'say', lambda t: said.append(t))
        monkeypatch.setattr(info, 'tts', tts)
        long_extract = 'One. Two. Three. Four.'
        monkeypatch.setattr(info.requests, 'get', lambda *a, **kw: _FakeResponse(200, {'type':'standard','extract':long_extract}))
        result = info.who_is('test')
        assert result == 'One. Two.' and 'Three' not in result

# --- info: news_today ---
class TestNewsToday:
    def test_multiple_headlines(self, monkeypatch):
        said = []
        monkeypatch.setattr(tts, 'say', lambda t: said.append(t))
        monkeypatch.setattr(info, 'tts', tts)
        data = {'articles': [{'title':'H1'},{'title':'H2'},{'title':'H3'}]}
        monkeypatch.setattr(info.requests, 'get', lambda *a, **kw: _FakeResponse(200, data))
        result = info.news_today()
        assert result and 'H1' in result and 'H2' in result

# --- info: currency_rate ---
class TestCurrencyRate:
    def test_speaks_rate(self, monkeypatch):
        said = []
        monkeypatch.setattr(tts, 'say', lambda t: said.append(t))
        monkeypatch.setattr(info, 'tts', tts)
        monkeypatch.setattr(info.requests, 'get', lambda *a, **kw: _FakeResponse(200, {'rates':{'INR':83.45}}))
        result = info.currency_rate('USD','INR')
        assert result and '83.45' in result
    def test_empty_code(self, monkeypatch):
        said = []
        monkeypatch.setattr(tts, 'say', lambda t: said.append(t))
        monkeypatch.setattr(info, 'tts', tts)
        result = info.currency_rate('   ')
        assert result is None and 'which currency' in said[0].lower()

# --- info: my_ip ---
class TestMyIp:
    def test_speaks_ip(self, monkeypatch):
        said = []
        monkeypatch.setattr(tts, 'say', lambda t: said.append(t))
        monkeypatch.setattr(info, 'tts', tts)
        monkeypatch.setattr(info.requests, 'get', lambda *a, **kw: _FakeResponse(200, {'ip':'1.2.3.4'}))
        result = info.my_ip()
        assert result and '1.2.3.4' in result

# --- character: new categories ---
class TestNewPhraseCategories:
    def test_status_exists(self):
        assert character.signature_phrase('status') is not None
    def test_proactive_exists(self):
        assert character.signature_phrase('proactive') is not None
    def test_greeting_pool_expanded(self):
        assert len(character.NIKKI.signature_phrases['greeting']) >= 6
    def test_jarvis_thinking_lines(self):
        pool = character.NIKKI.signature_phrases['thinking']
        assert any(line in pool for line in ('Running that now.','On it.','Cross-referencing...'))

# --- llm: prompt + tokens ---
class TestLlmUpgrades:
    def test_system_prompt_not_pet(self):
        assert 'pet' not in llm._SYSTEM_PROMPT.lower()
    def test_system_prompt_is_assistant(self):
        assert 'assistant' in llm._SYSTEM_PROMPT.lower() or 'intelligent' in llm._SYSTEM_PROMPT.lower()
    def test_max_tokens_120(self, monkeypatch):
        captured = {}
        def _fake_chat(messages, *, max_tokens=0, temperature=0): captured['t'] = max_tokens; return None
        monkeypatch.setenv('NIKKI_LLM_API_KEY', 'sk-test')
        monkeypatch.setattr(llm, 'chat', _fake_chat)
        llm.complete('hi', {})
        assert captured.get('t', 0) >= 120
    def test_format_context_filters_mid_needs(self):
        ctx = {'hour':None,'time_of_day':None,'mood':None,
               'needs':{'energy':90,'stress':50,'curiosity':20},
               'recent_app':None,'last_interaction_s':None,'affection':None,'memory_events':[]}
        f = llm._format_context(ctx)
        assert 'energy' in f and 'curiosity' in f and 'stress' not in f
    def test_format_context_underscore_to_space(self):
        ctx = {'hour':None,'time_of_day':None,'mood':None,'needs':{},
               'recent_app':None,'last_interaction_s':None,'affection':None,
               'memory_events':[('app_focused','vs code')]}
        f = llm._format_context(ctx)
        assert 'app focused' in f and 'app_focused' not in f

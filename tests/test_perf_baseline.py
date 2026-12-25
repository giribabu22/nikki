import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("perf_baseline", ROOT / "scripts" / "perf_baseline.py")
perf = importlib.util.module_from_spec(_spec)
sys.modules["perf_baseline"] = perf
_spec.loader.exec_module(perf)

IMPORTTIME = """import time: self [us] | cumulative | imported package
import time:       120 |        120 |   _io
import time:      2000 |       5000 |     mcp_types
import time:      1000 |    2600000 |   mcp
import time:       500 |    3000000 | nikki.ui.bubble
"""


def test_the_harness_never_imports_nikki_in_its_own_process():
    code = ("import json, runpy, sys; runpy.run_path('scripts/perf_baseline.py', run_name='perf_probe'); "
            "print(json.dumps(sorted(m for m in sys.modules if m == 'nikki' or m.startswith('nikki.'))))")
    out = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    assert json.loads(out.stdout.strip().splitlines()[-1]) == []


def test_importtime_output_is_parsed_by_module():
    rows = perf.parse_importtime(IMPORTTIME)
    assert rows["mcp"]["cumulative_s"] == pytest.approx(2.6)
    assert rows["nikki.ui.bubble"]["self_s"] == pytest.approx(0.0005)
    assert rows["mcp_types"]["depth"] == 2
    assert "import" not in rows


def test_the_env_copy_drops_secrets_and_keeps_settings():
    text = "\n".join([
        "NIKKI_LLM_API_KEY=sk-secret-1", "NIKKI_BLOG_PASSWORD=hunter2", "NIKKI_FALLBACK_PASSPHRASE=pp",
        "export GITHUB_TOKEN=ghp_x", "NIKKI_TALK_HOTKEY=ctrl+alt+n", "NIKKI_STT_BACKEND=google",
        ";(M434SP))", "# NIKKI_OLD_TOKEN=1",
    ])
    kept, dropped = perf.filter_env(text)
    assert dropped == 4
    for secret in ("sk-secret-1", "hunter2", "=pp", "ghp_x"):
        assert secret not in kept
    assert "NIKKI_TALK_HOTKEY=ctrl+alt+n" in kept
    assert "NIKKI_STT_BACKEND=google" in kept
    assert ";(M434SP))" in kept


def test_milestones_take_the_first_matching_line():
    lines = [(0.5, "Nikki: starting"), (2.0, "Nikki: brain: Ollama ready"), (9.0, "Nikki: Showing companion window"),
             (9.2, "Nikki: press Ctrl+Alt+N anywhere to talk"), (12.0, "Nikki: press Ctrl+Alt+N anywhere to talk")]
    marks = perf.milestones(lines)
    assert marks == {"first_output": 0.5, "brain_status": 2.0, "window_shown": 9.0, "ready": 9.2}


def test_throttle_bits_are_decoded():
    assert perf.throttle_reasons(0x4 | 0x20) == ["sw_power_cap", "sw_thermal"]
    assert perf.throttle_reasons(0x1) == []


def test_gpu_results_stay_provisional_until_seen_unthrottled_under_load():
    throttled = {"utilization_gpu": 100.0, "pstate": "P8", "throttle": ["sw_power_cap"], "clocks_sm": 210.0}
    clean = {"utilization_gpu": 97.0, "pstate": "P0", "throttle": [], "clocks_sm": 2600.0}
    idle = {"utilization_gpu": 0.0, "pstate": "P8", "throttle": []}
    assert perf.gpu_verdict([idle, throttled])["state"] == "throttled"
    assert perf.gpu_verdict([idle, throttled])["provisional"] is True
    assert perf.gpu_verdict([idle])["state"] == "unverified"
    assert perf.gpu_verdict([idle])["provisional"] is True
    assert perf.gpu_verdict([idle, clean]) == {"state": "unthrottled", "provisional": False, "busy_samples": 1}


def test_compare_lists_shared_metrics_and_marks_gpu_rows_provisional():
    before = {"label": "before", "created": "t0", "git": {"commit": "a"}, "provisional": True,
              "metrics": {"live.ready_s": 37.0, "live.local_brain_ready_s": 35.0, "live.mcp_loaded_by_ready": 1,
                          "only.before": 1}}
    after = {"label": "after", "created": "t1", "git": {"commit": "a"}, "provisional": True,
             "metrics": {"live.ready_s": 33.0, "live.local_brain_ready_s": 34.0, "live.mcp_loaded_by_ready": 0}}
    text = perf.compare(before, after)
    assert "| live.ready_s | 37 | 33 | -4 | -10.8% |" in text
    assert "| live.local_brain_ready_s † | 35 | 34 |" in text
    assert "| live.mcp_loaded_by_ready | 1 | 0 | -1 | -100.0% |" in text
    assert "Only in one file: only.before" in text


@pytest.mark.parametrize("row, expected", [
    ((1, "python.exe", ["C:/v/python.exe", "main.py"], "C:/work/nikki"), True),
    ((2, "python.exe", ["python", "-m", "nikki.ai.local_llm_server", "--port", "9379"], ""), True),
    ((3, "Nikki.exe", ["C:/Program Files/Nikki/Nikki.exe"], ""), True),
    ((4, "pythonw.exe", ["pythonw", "C:/work/nikki/main.py"], "C:/"), True),
    ((5, "python.exe", ["python", "-m", "pytest", "tests"], "C:/work/nikki"), False),
    ((6, "python.exe", ["python", "scripts/perf_baseline.py", "live"], "C:/work/nikki"), False),
    ((7, "python.exe", ["python", "other/main.py"], "C:/elsewhere"), False),
    ((8, "python.exe", ["C:/py/python.exe", "C:/Temp/nikki-perf-x/tree/_perf_boot.py"], "C:/Temp"), True),
])
def test_a_running_nikki_is_recognised(row, expected):
    assert (perf.running_nikki([row]) == [row[0]]) is expected


def _fake_install(tmp_path):
    src = tmp_path / "src"
    (src / "nikki" / "core").mkdir(parents=True)
    (src / "nikki" / "core" / "config.py").write_text("", encoding="utf-8")
    (src / "main.py").write_text("", encoding="utf-8")
    env = tmp_path / "real.env"
    env.write_text("NIKKI_LLM_API_KEY=sk-real\nNIKKI_STT_BACKEND=google\n", encoding="utf-8")
    data = tmp_path / "realdata"
    (data / "models" / "kokoro").mkdir(parents=True)
    (data / "models" / "kokoro" / "voice.onnx").write_bytes(b"weights")
    (data / "setup_done.json").write_text("{}", encoding="utf-8")
    (data / "memory.db").write_bytes(b"memories")
    return src, env, data


def test_the_tree_copy_isolates_env_and_data_and_cleans_up_safely(tmp_path):
    src, env, data = _fake_install(tmp_path)
    tree = perf.prepare_tree(src, link_models=True, env_file=env, data_dir=data)
    try:
        copied_env = (tree.root / ".env").read_text(encoding="utf-8")
        assert "sk-real" not in copied_env and "NIKKI_STT_BACKEND=google" in copied_env
        assert tree.env_dropped == 1
        assert tree.markers == ["setup_done.json"]
        assert not (tree.root / "data" / "memory.db").exists()
        assert perf.is_link(tree.root / "data" / "models")
        assert (tree.root / "data" / "models" / "kokoro" / "voice.onnx").read_bytes() == b"weights"
        assert (tree.root / "_perf_boot.py").is_file()
    finally:
        assert perf.cleanup_tree(tree, keep=False) == "removed"
    assert not tree.scratch.exists()
    assert (data / "models" / "kokoro" / "voice.onnx").read_bytes() == b"weights"
    assert env.read_text(encoding="utf-8").startswith("NIKKI_LLM_API_KEY=sk-real")


def _scratch(temp, name, owner=None, boot=True, age=0.0):
    scratch = temp / name
    (scratch / "tree" / "data").mkdir(parents=True)
    if boot:
        (scratch / "tree" / "_perf_boot.py").write_text("", encoding="utf-8")
    if owner is not None:
        (scratch / perf.OWNER).write_text(json.dumps(owner), encoding="utf-8")
    if age:
        stamp = os.stat(scratch).st_mtime - age
        os.utime(scratch, (stamp, stamp))
    return scratch


def test_the_tree_records_the_harness_as_its_owner(tmp_path):
    src, env, data = _fake_install(tmp_path)
    tree = perf.prepare_tree(src, link_models=False, env_file=env, data_dir=data)
    try:
        assert perf._owner_alive(tree.scratch) is True
        assert perf.stale_trees(tree.scratch.parent, processes=[]).count(tree.scratch) == 0
    finally:
        perf.cleanup_tree(tree, keep=False)


def test_only_trees_left_by_a_dead_harness_are_stale(tmp_path):
    me = perf._owner_record()
    dead = _scratch(tmp_path, "nikki-perf-dead", owner={"pid": me["pid"], "created": me["created"] - 999})
    _scratch(tmp_path, "nikki-perf-live", owner=me)
    old = _scratch(tmp_path, "nikki-perf-old", age=2 * perf.LEGACY_STALE_S)
    _scratch(tmp_path, "nikki-perf-recent")
    _scratch(tmp_path, "nikki-perf-imports-x", boot=False, age=2 * perf.LEGACY_STALE_S)
    _scratch(tmp_path, "unrelated", owner={"pid": me["pid"], "created": 0})
    assert perf.stale_trees(tmp_path, processes=[]) == [dead, old]
    using = [(1, "python.exe", ["python", str(dead / "tree" / "_perf_boot.py")], "")]
    assert perf.stale_trees(tmp_path, processes=using) == [old]


def test_sweeping_a_stale_tree_keeps_the_linked_models(tmp_path, monkeypatch):
    models = tmp_path / "realdata" / "models"
    models.mkdir(parents=True)
    (models / "voice.onnx").write_bytes(b"weights")
    temp = tmp_path / "temp"
    stale = _scratch(temp, "nikki-perf-gone", owner={"pid": os.getpid(), "created": 0})
    perf.make_link(stale / "tree" / "data" / "models", models)
    monkeypatch.setattr(perf, "_process_rows", lambda: iter([]))
    assert perf.sweep_stale_trees(temp) == ["nikki-perf-gone: removed"]
    assert not stale.exists()
    assert (models / "voice.onnx").read_bytes() == b"weights"


def test_sweeping_refuses_a_real_models_directory(tmp_path, monkeypatch):
    temp = tmp_path / "temp"
    stale = _scratch(temp, "nikki-perf-odd", owner={"pid": os.getpid(), "created": 0})
    (stale / "tree" / "data" / "models").mkdir()
    (stale / "tree" / "data" / "models" / "keep.bin").write_bytes(b"x")
    monkeypatch.setattr(perf, "_process_rows", lambda: iter([]))
    assert perf.sweep_stale_trees(temp)[0].startswith("nikki-perf-odd: kept")
    assert (stale / "tree" / "data" / "models" / "keep.bin").read_bytes() == b"x"


def test_cleanup_never_deletes_a_real_directory_posing_as_the_link(tmp_path):
    real = tmp_path / "scratch" / "tree" / "data" / "models"
    real.mkdir(parents=True)
    (real / "keep.bin").write_bytes(b"x")
    tree = perf.Tree(tmp_path / "scratch", tmp_path / "scratch" / "tree", real, 0, None, [])
    assert perf.cleanup_tree(tree, keep=False).startswith("kept")
    assert (real / "keep.bin").read_bytes() == b"x"


def test_fingerprints_catch_env_and_data_writes_but_skip_models(tmp_path):
    _src, env, data = _fake_install(tmp_path)
    before = perf.fingerprint_user_files(env, data)
    assert not any(name.startswith("models/") for name in before["files"])
    (data / "models" / "kokoro" / "voice.onnx").write_bytes(b"changed weights")
    assert perf.diff_fingerprints(before, perf.fingerprint_user_files(env, data))["data_unchanged"] is True
    (data / "memory.db").write_bytes(b"memories, edited")
    env.write_text("NIKKI_STT_BACKEND=whisper\n", encoding="utf-8")
    diff = perf.diff_fingerprints(before, perf.fingerprint_user_files(env, data))
    assert diff["env_unchanged"] is False
    assert diff["data_unchanged"] is False and diff["data_changed"] == ["memory.db"]


def _sample(t, rss, cpu, threads, uss=None):
    return {"t": t, "roles": {"main": {"rss_mb": rss, "cpu_pct": cpu, "threads": threads, "uss_mb": uss}},
            "ollama_runner_rss_mb": 0.0, "sys_available_mb": 12000.0, "sys_cpu_pct": 5.0}


def test_live_analysis_reports_milestones_memory_threads_and_probes():
    lines = [(0.4, "Nikki: hi"), (6.0, "Nikki: press Ctrl+Alt+N anywhere to talk")]
    samples = [_sample(t, 100.0 + t, 50.0 if t < 6 else 1.0, 42, 300.0 if t == 70 else None) for t in range(0, 80)]
    gpu = [{"t": 70.0, "memory_used": 1200.0}]
    probe = [
        {"kind": "probe_threads", "count": 2, "t": 0.0},
        {"kind": "import", "module": "mcp", "thread": "hub-runtime", "t": 30.0},
        {"kind": "lag", "s": 1.5, "t": 3.0}, {"kind": "lag", "s": 0.004, "t": 20.0}, {"kind": "lag", "s": 0.2, "t": 21},
        {"kind": "stack", "leaf": "socket.py:connect", "nikki": ["nikki/main.py:main", "nikki/ai/local_brain.py:_healthy"],
         "t": 1.0},
        {"kind": "stack", "leaf": "x.py:f", "nikki": ["nikki/ui/bubble.py:run"], "t": 2.0},
    ]
    result = perf.analyze_live(lines, samples, gpu, probe, idle_from=69.0, stack_s=0.2)
    m = result["metrics"]
    assert m["live.ready_s"] == 6.0 and m["live.first_output_s"] == 0.4
    assert m["live.main_threads.idle_max"] == 40
    assert m["live.main_rss_mb.idle_mean"] == pytest.approx(174.0)
    assert m["live.main_uss_mb.idle_mean"] == 300.0
    assert m["live.main_cpu_pct.idle_mean"] == 1.0
    assert m["live.vram_used_mib.idle_mean"] == 1200.0
    assert m["live.mcp_loaded_during_run"] == 1 and m["live.mcp_loaded_by_ready"] == 0
    assert m["live.mcp_first_import_on_main"] == 0
    assert m["live.ui_lag.startup_max_s"] == 1.5 and m["live.ui_lag.post_ready_max_s"] == 0.2
    assert result["ui_lag"]["post_ready_over_100ms"] == 1
    assert m["live.main_thread_health_probe_s"] == 0.2


class _FakeProc:
    def __init__(self, pid, cmdline, rss_mb, threads, kids=()):
        self.pid, self._cmdline, self._rss, self._threads, self._kids = pid, cmdline, rss_mb, threads, list(kids)

    def oneshot(self):
        return self

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def cmdline(self):
        return self._cmdline

    def children(self, recursive=False):
        found = []
        for kid in self._kids:
            found.append(kid)
            if recursive:
                found.extend(kid.children(recursive=True))
        return found

    def cpu_times(self):
        return SimpleNamespace(user=1.0, system=0.5)

    def memory_info(self):
        return SimpleNamespace(rss=self._rss * 2**20)

    def memory_full_info(self):
        return SimpleNamespace(uss=self._rss * 2**20)

    def num_threads(self):
        return self._threads


def test_the_app_behind_the_venv_launcher_is_measured_as_main():
    brain = _FakeProc(30, ["python", "-m", "nikki.ai.local_llm_server"], 400.0, 12)
    app = _FakeProc(20, ["C:/py/python.exe", "C:/t/tree/_perf_boot.py"], 500.0, 90, [brain])
    launcher = _FakeProc(10, [".venv/Scripts/python.exe", "C:/t/tree/_perf_boot.py"], 4.0, 3, [app])
    sample = perf.sample_tree(launcher, {}, True, 0.0, [])
    assert sample["roles"]["main"]["rss_mb"] == 500.0 and sample["roles"]["main"]["threads"] == 90
    assert sample["roles"]["launcher"]["rss_mb"] == 4.0
    assert sample["roles"]["local_llm"]["rss_mb"] == 400.0
    direct = _FakeProc(40, ["C:/py/python.exe", "C:/t/tree/_perf_boot.py"], 450.0, 80)
    assert perf.sample_tree(direct, {}, False, 0.0, [])["roles"]["main"]["rss_mb"] == 450.0


def test_live_refuses_to_start_while_nikki_runs(monkeypatch):
    monkeypatch.setattr(perf, "live_blockers", lambda: ["Nikki is running (PID 1)"])
    monkeypatch.setattr(perf, "prepare_tree", lambda *a, **k: pytest.fail("must not prepare a tree"))
    with pytest.raises(SystemExit, match="Nikki is running"):
        perf.live_once(ROOT, "user", 1.0, 0.0, 0.0, 0.0, {}, False)


@pytest.mark.parametrize("override", ["NIKKI_DATA_DIR=C:/elsewhere", "NIKKI_PERF_PROBE=x", "PATH=C:/"])
def test_live_env_overrides_cannot_redirect_isolation(override):
    args = SimpleNamespace(env=[override], runs=1)
    with pytest.raises(SystemExit, match="not allowed"):
        perf.run_live(ROOT, args)


def test_the_probe_programs_compile():
    compile(perf._BOOT, "_perf_boot.py", "exec")
    compile(perf._IMPORT_PROBE, "import_probe", "exec")
    assert "sys.exit(97)" in perf._BOOT


def test_merge_takes_medians_and_keeps_the_spread():
    runs = [{"mode": "live", "label": f"r{i}", "provisional": i == 2, "runs": [{"i": i}],
             "metrics": {"live.ready_s": v, "live.mcp_loaded_by_ready": 1}} for i, v in enumerate((30.0, 36.0, 33.0))]
    merged = perf.merge(runs, "after")
    assert merged["metrics"] == {"live.mcp_loaded_by_ready": 1, "live.ready_s": 33.0}
    assert merged["spread"]["live.ready_s"] == [30.0, 36.0, 33.0]
    assert merged["merged_from"] == 3 and merged["label"] == "after" and merged["provisional"] is True
    assert [r["i"] for r in merged["runs"]] == [0, 1, 2]
    with pytest.raises(SystemExit, match="mix modes"):
        perf.merge([{"mode": "live"}, {"mode": "imports"}], None)


def test_results_land_under_artifacts_by_default(tmp_path, monkeypatch):
    monkeypatch.setattr(perf, "OUT_DIR", tmp_path / "perf")
    path = perf.save({"metrics": {"a": 1}}, None, "imports", "before")
    assert path.parent == tmp_path / "perf" and path.name.endswith("_imports_before.json")
    assert json.loads(path.read_text(encoding="utf-8")) == {"metrics": {"a": 1}}


def test_no_absolute_user_paths_in_the_git_block():
    info = perf.git_info(ROOT)
    assert set(info) == {"commit", "tracked_changes", "source"}
    assert os.sep not in str(info["source"])


@pytest.mark.parametrize("probe", [perf.imports_once, perf.importtime_once])
def test_failed_import_process_is_not_reported_as_a_measurement(monkeypatch, tmp_path, probe):
    monkeypatch.setattr(perf.subprocess, "run", lambda *a, **k: SimpleNamespace(
        returncode=1, stdout='{"total_s": 0.1}', stderr=IMPORTTIME))
    with pytest.raises(RuntimeError, match="failed"):
        probe(tmp_path)


def test_merge_rejects_different_profiles():
    with pytest.raises(SystemExit, match="mix profiles"):
        perf.merge([{"mode": "live", "profile": "user"},
                    {"mode": "live", "profile": "lightweight"}], None)


@pytest.mark.parametrize("args", [
    ["imports", "--runs", "0"], ["imports", "--warmup", "-1"],
    ["live", "--duration", "0"], ["live", "--idle-from", "120"],
    ["live", "--lag-interval", "-1"],
])
def test_invalid_measurement_options_fail_before_launch(monkeypatch, args):
    monkeypatch.setattr(perf, "result_envelope", lambda *a: pytest.fail("must not start measuring"))
    with pytest.raises(SystemExit) as exc:
        perf.main(args)
    assert exc.value.code == 2


def test_windows_private_bytes_are_distinct_from_uss(monkeypatch):
    app = _FakeProc(40, ["python", "_perf_boot.py"], 100, 8)
    monkeypatch.setattr(app, "memory_info", lambda: SimpleNamespace(rss=100 * 2**20, private=300 * 2**20))
    sample = perf.sample_tree(app, {}, True, 0.0, [])
    assert sample["roles"]["main"]["private_mb"] == 300
    assert sample["roles"]["main"]["uss_mb"] == 100
    result = perf.analyze_live([], [sample], [], [], idle_from=0, stack_s=0)
    assert result["metrics"]["live.main_private_mb.idle_mean"] == 300


def test_live_cleans_the_isolated_tree_when_launch_fails(monkeypatch):
    tree = object()
    cleaned = []
    monkeypatch.setattr(perf, "live_blockers", lambda: [])
    monkeypatch.setattr(perf, "prepare_tree", lambda *a, **k: tree)
    monkeypatch.setattr(perf, "cleanup_tree", lambda value, keep: cleaned.append((value, keep)))

    def fail(*args):
        raise OSError("launch failed")

    monkeypatch.setattr(perf, "_measure_live", fail)
    with pytest.raises(OSError, match="launch failed"):
        perf.live_once(ROOT, "user", 120, 69, 0.25, 0, {}, False)
    assert cleaned == [(tree, False)]

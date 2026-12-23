from __future__ import annotations

import concurrent.futures
import importlib.util
from pathlib import Path
from unittest.mock import patch

import pytest

from nikki.core import http_pool

_SCRIPT_PATH = Path(__file__).resolve().parent.parent / "scripts" / "resource_inventory.py"


def _load_inventory_module():
    spec = importlib.util.spec_from_file_location("resource_inventory", _SCRIPT_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(autouse=True)
def _reset_pool():
    http_pool.close_all()
    yield
    http_pool.close_all()


def test_get_session_reuses_per_origin_and_normalizes_key():
    s1 = http_pool.get_session("http://127.0.0.1:11434")
    s2 = http_pool.get_session("  HTTP://127.0.0.1:11434  ")
    s3 = http_pool.get_session("https://api.example.com")

    assert s1 is s2
    assert s1 is not s3
    assert http_pool.pool_size() == 2

    adapter = s1.get_adapter("http://127.0.0.1:11434")
    assert adapter._pool_connections == http_pool.DEFAULT_POOL_CONNECTIONS
    assert adapter._pool_maxsize == http_pool.DEFAULT_POOL_MAXSIZE


def test_get_session_bounds_pool_and_evicts_oldest():
    s1 = http_pool.get_session("origin-1", max_sessions=2)
    s2 = http_pool.get_session("origin-2", max_sessions=2)
    # Touch origin-1 so origin-2 becomes the oldest.
    assert http_pool.get_session("origin-1", max_sessions=2) is s1

    with patch.object(s2, "close", wraps=s2.close) as close_s2:
        s3 = http_pool.get_session("origin-3", max_sessions=2)

    assert http_pool.pool_size() == 2
    assert close_s2.call_count == 1
    assert http_pool.get_session("origin-1", max_sessions=2) is s1
    assert http_pool.get_session("origin-3", max_sessions=2) is s3
    assert http_pool.get_session("origin-2", max_sessions=2) is not s2


def test_get_session_thread_safe_concurrent_access():
    def worker(i: int):
        return http_pool.get_session(f"origin-{i % 3}", max_sessions=4)

    with concurrent.futures.ThreadPoolExecutor(max_workers=12) as pool:
        results = list(pool.map(worker, range(60)))

    assert http_pool.pool_size() == 3
    by_key = {k: http_pool.get_session(f"origin-{k}", max_sessions=4) for k in range(3)}
    for i, sess in enumerate(results):
        assert sess is by_key[i % 3]


def test_close_session_and_close_all():
    s1 = http_pool.get_session("a")
    s2 = http_pool.get_session("b")

    with patch.object(s1, "close", wraps=s1.close) as close_s1, patch.object(
        s2, "close", wraps=s2.close
    ) as close_s2:
        assert http_pool.close_session("a") is True
        assert http_pool.close_session("a") is False
        assert http_pool.pool_size() == 1
        assert close_s1.call_count == 1

        closed = http_pool.close_all()
        assert closed == 1
        assert http_pool.pool_size() == 0
        assert close_s2.call_count == 1


def test_resource_inventory_read_only_accurate_sizes_and_missing(tmp_path: Path):
    inv = _load_inventory_module()

    cache_a = tmp_path / "cache_a"
    nested = cache_a / "sub"
    nested.mkdir(parents=True)
    f1 = cache_a / "model.bin"
    f2 = nested / "weights.bin"
    f1.write_bytes(b"a" * 1024)
    f2.write_bytes(b"b" * 2048)

    missing = tmp_path / "does_not_exist"
    fake_venv = tmp_path / "venv"
    fake_venv.mkdir()
    vf = fake_venv / "lib.py"
    vf.write_bytes(b"x" * 512)

    snap = inv.collect_inventory(
        cache_dirs=[("cache_a", cache_a), ("missing", missing)],
        venv_dir=fake_venv,
        include_venv=True,
        packages=("pytest", "definitely-not-installed-xyz-123"),
    )

    assert snap["read_only"] is True
    assert len(snap["model_caches"]) == 1
    entry = snap["model_caches"][0]
    assert entry["name"] == "cache_a"
    assert entry["file_count"] == 2
    assert entry["size_bytes"] == 3072
    assert entry["truncated"] is False
    assert entry["errors"] == 0

    assert snap["venv"] is not None
    assert snap["venv"]["file_count"] == 1
    assert snap["venv"]["size_bytes"] == 512

    pkg_names = [p["name"] for p in snap["packages"]]
    assert "pytest" in pkg_names
    assert "definitely-not-installed-xyz-123" not in pkg_names

    # Ensure nothing was modified or deleted.
    assert f1.read_bytes() == b"a" * 1024
    assert f2.read_bytes() == b"b" * 2048
    assert vf.read_bytes() == b"x" * 512

    text = inv.format_text(snap)
    assert "Nikki Resource Inventory (read-only)" in text
    assert "cache_a:" in text


def test_resource_inventory_handles_unreadable_dir_and_max_files(tmp_path: Path):
    inv = _load_inventory_module()

    unreadable = tmp_path / "locked"
    unreadable.mkdir()
    (unreadable / "secret.bin").write_bytes(b"123")

    with patch("os.scandir", side_effect=PermissionError("denied")):
        snap = inv.collect_inventory(
            cache_dirs=[("locked", unreadable)],
            include_venv=False,
            packages=(),
        )

    assert len(snap["model_caches"]) == 1
    assert snap["model_caches"][0]["errors"] == 1
    assert snap["model_caches"][0]["file_count"] == 0

    many = tmp_path / "many"
    many.mkdir()
    for i in range(5):
        (many / f"f{i}.bin").write_bytes(b"z" * 10)

    bounded = inv.collect_inventory(
        cache_dirs=[("many", many)],
        include_venv=False,
        packages=(),
        max_files=2,
    )
    entry = bounded["model_caches"][0]
    assert entry["file_count"] == 2
    assert entry["truncated"] is True

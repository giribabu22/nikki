from __future__ import annotations

import json
import subprocess

from nikki.agent import docker_services as ds


class FakeDocker:
    def __init__(self, ps="", code=0, missing=False):
        self.calls = []
        self.ps = ps
        self.code = code
        self.missing = missing

    def __call__(self, args, timeout):
        self.calls.append(args)
        if self.missing:
            raise FileNotFoundError("docker")
        if args[:2] == ["docker", "info"]:
            return self.code, "27.5.1\n", "" if self.code == 0 else "Cannot connect to the Docker daemon"
        if "ps" in args:
            return 0, self.ps, ""
        return self.code, "", "" if self.code == 0 else "Error: pull access denied\n"


def test_docker_state_explains_missing_stopped_and_running():
    assert ds.docker_state(FakeDocker(missing=True))[1].startswith("Docker isn't installed")
    assert "not running" in ds.docker_state(FakeDocker(code=1))[1]
    ok, text = ds.docker_state(FakeDocker())
    assert ok and "27.5.1" in text


def test_docker_state_reports_a_slow_daemon():
    def slow(args, timeout):
        raise subprocess.TimeoutExpired(args, timeout)

    assert "didn't answer" in ds.docker_state(slow)[1]


def test_status_reads_both_json_shapes_and_marks_the_rest_stopped():
    lines = "\n".join(json.dumps(r) for r in [{"Service": "nikki-browser", "State": "running"}])
    assert ds.status(FakeDocker(ps=lines)) == {
        "nikki-browser": "running",
        "nikki-search": "stopped",
        "nikki-sandbox": "stopped",
    }
    array = json.dumps([
        {"Service": "nikki-search", "State": "running"},
        {"Service": "nikki-browser", "State": "exited"},
        {"Service": "nikki-sandbox", "State": "running"},
    ])
    assert ds.status(FakeDocker(ps=array)) == {
        "nikki-browser": "stopped",
        "nikki-search": "running",
        "nikki-sandbox": "running",
    }
    assert ds.status(FakeDocker(ps="")) == {
        "nikki-browser": "stopped",
        "nikki-search": "stopped",
        "nikki-sandbox": "stopped",
    }


def test_start_and_stop_name_one_service_in_the_compose_file():
    fake = FakeDocker()
    assert ds.start("nikki-search", fake) == (True, "Search (SearXNG) is running.")
    args = fake.calls[-1]
    assert args[:3] == ["docker", "compose", "-f"] and args[3].endswith("docker-compose.yml")
    assert args[4:] == ["up", "-d", "nikki-search"]
    assert ds.stop("nikki-browser", fake)[0]
    assert fake.calls[-1][4:] == ["stop", "nikki-browser"]


def test_start_refuses_unknown_services_and_reports_errors():
    fake = FakeDocker()
    ok, text = ds.start("postgres", fake)
    assert not ok and "isn't one of my containers" in text and fake.calls == []
    ok, text = ds.start("nikki-browser", FakeDocker(code=1))
    assert not ok and "pull access denied" in text


def test_compose_file_ships_with_both_services_bound_to_this_pc():
    path = ds.compose_file()
    assert path is not None
    text = path.read_text(encoding="utf-8")
    for name in ds.SERVICES:
        assert f"{name}:" in text
    assert '"127.0.0.1:3100:3100"' in text and '"127.0.0.1:8080:8080"' in text
    assert "0.0.0.0:" not in text.replace("--host 0.0.0.0", "")


def test_sandbox_lifecycle_helpers_and_alias():
    fake = FakeDocker(ps=json.dumps([{"Service": "nikki-sandbox", "State": "running"}]))
    assert ds.sandbox_status(fake) == "running"
    assert "--profile" in fake.calls[-1] and "sandbox" in fake.calls[-1]

    assert ds.sandbox_status(FakeDocker(ps="")) == "stopped"

    assert ds.start_sandbox(fake) == (True, "Execution sandbox is running.")
    assert fake.calls[-1][4:] == ["--profile", "sandbox", "up", "-d", "nikki-sandbox"]

    assert ds.stop_sandbox(fake) == (True, "Execution sandbox stopped.")
    assert fake.calls[-1][4:] == ["--profile", "sandbox", "stop", "nikki-sandbox"]

    assert ds.start("sandbox", fake) == (True, "Execution sandbox is running.")
    assert fake.calls[-1][4:] == ["--profile", "sandbox", "up", "-d", "nikki-sandbox"]

    assert ds.stop("sandbox", fake) == (True, "Execution sandbox stopped.")
    assert fake.calls[-1][4:] == ["--profile", "sandbox", "stop", "nikki-sandbox"]


def test_sandbox_dockerfile_and_compose_hardening():
    compose = ds.compose_file()
    assert compose is not None
    dockerfile = compose.parent / "sandbox.Dockerfile"
    assert dockerfile.is_file()
    df_text = dockerfile.read_text(encoding="utf-8")
    assert "FROM python:3.11-slim" in df_text
    assert "nodejs" in df_text and "npm" in df_text
    assert "useradd" in df_text and "nikki" in df_text
    assert "\nUSER nikki\n" in df_text
    assert "\nUSER root" not in df_text

    compose_text = compose.read_text(encoding="utf-8")
    sandbox_section = compose_text.split("nikki-sandbox:", 1)[1].split("\nconfigs:", 1)[0]
    assert "profiles:" in sandbox_section and "- sandbox" in sandbox_section
    assert "cap_drop:" in sandbox_section and "- ALL" in sandbox_section
    assert "no-new-privileges:true" in sandbox_section
    assert "mem_limit:" in sandbox_section and "cpus:" in sandbox_section and "pids_limit:" in sandbox_section
    assert 'user: "10001:10001"' in sandbox_section
    assert "HTTP_PROXY:" in sandbox_section and "HTTPS_PROXY:" in sandbox_section
    assert "host.docker.internal" in sandbox_section

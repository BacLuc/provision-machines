import os
import runpy
import subprocess
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any, cast

import pytest

FILES = Path(__file__).parents[1] / "deploys/development_tools/ai_agent_devcontainer/files"
CHECK = FILES / "check-ai-agent-devcontainer.sh"
INPUTS = ("Dockerfile", "compose.yml", "devcontainer.json", "init-home.sh")
SERVICE = FILES / "check-ai-agent-devcontainer.service"
TIMER = FILES / "check-ai-agent-devcontainer.timer"
DEPLOY = Path(__file__).parents[1] / "deploys/development_tools/ai_agent_devcontainer/deploy.py"


def setup(tmp_path: Path) -> tuple[Path, Path, Path]:
    home = tmp_path / "home"
    config_dir = home / "projects/provision-machines/deploys/development_tools/ai_agent_devcontainer/files"
    config_dir.mkdir(parents=True)
    for name in INPUTS:
        (config_dir / name).write_text((FILES / name).read_text())
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    docker = bin_dir / "docker"
    docker.write_text(
        '#!/bin/bash\n'
        'printf "%s\\n" "$*" >> "$DOCKER_LOG"\n'
        'if [[ "$1" == "image" && "$2" == "inspect" ]]; then\n'
        '  [[ -f "$DOCKER_IMAGE" ]]\n'
        '  exit\n'
        'fi\n'
        'if [[ "$1" == "compose" ]]; then\n'
        '  touch "$DOCKER_IMAGE"\n'
        'fi\n'
    )
    docker.chmod(0o755)
    log = tmp_path / "docker.log"
    log.touch()
    return home, bin_dir, log


def run_check(tmp_path: Path, home: Path, bin_dir: Path, log: Path) -> subprocess.CompletedProcess[str]:
    env = os.environ | {
        "HOME": str(home),
        "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
        "DOCKER_LOG": str(log),
        "DOCKER_IMAGE": str(tmp_path / "docker-image"),
        "PROVISION_MACHINES_DIR": "projects/provision-machines",
    }
    return subprocess.run(["bash", str(CHECK)], env=env, cwd=tmp_path, text=True, capture_output=True, timeout=10)


def test_first_run_builds_and_writes_fingerprint(tmp_path: Path) -> None:
    home, bin_dir, log = setup(tmp_path)
    result = run_check(tmp_path, home, bin_dir, log)
    assert result.returncode == 0, result.stderr
    config_dir = home / "projects/provision-machines/deploys/development_tools/ai_agent_devcontainer/files"
    assert f"compose -f {config_dir}/compose.yml build" in log.read_text()
    fingerprint = home / ".config/ai-agent-devcontainer/build-fingerprint"
    assert fingerprint.exists()
    value = fingerprint.read_text().strip()
    assert len(value) == 64
    assert all(char in "0123456789abcdef" for char in value)


def test_unchanged_second_run_skips_build(tmp_path: Path) -> None:
    home, bin_dir, log = setup(tmp_path)
    run_check(tmp_path, home, bin_dir, log)
    fingerprint = home / ".config/ai-agent-devcontainer/build-fingerprint"
    before = fingerprint.read_text()
    log.write_text("")
    result = run_check(tmp_path, home, bin_dir, log)
    assert result.returncode == 0, result.stderr
    assert "build" not in log.read_text()
    assert "up to date" in result.stdout
    assert fingerprint.read_text() == before


def test_missing_image_triggers_rebuild_with_unchanged_fingerprint(tmp_path: Path) -> None:
    home, bin_dir, log = setup(tmp_path)
    run_check(tmp_path, home, bin_dir, log)
    fingerprint = home / ".config/ai-agent-devcontainer/build-fingerprint"
    before = fingerprint.read_text()
    (tmp_path / "docker-image").unlink()
    log.write_text("")
    result = run_check(tmp_path, home, bin_dir, log)
    assert result.returncode == 0, result.stderr
    assert "build" in log.read_text()
    assert fingerprint.read_text() == before
    assert (tmp_path / "docker-image").exists()


def test_dockerfile_change_triggers_rebuild(tmp_path: Path) -> None:
    home, bin_dir, log = setup(tmp_path)
    run_check(tmp_path, home, bin_dir, log)
    fingerprint = home / ".config/ai-agent-devcontainer/build-fingerprint"
    before = fingerprint.read_text()
    config_dir = home / "projects/provision-machines/deploys/development_tools/ai_agent_devcontainer/files"
    dockerfile = config_dir / "Dockerfile"
    dockerfile.write_text(dockerfile.read_text() + "changed\n")
    log.write_text("")
    result = run_check(tmp_path, home, bin_dir, log)
    assert result.returncode == 0, result.stderr
    assert "build" in log.read_text()
    assert fingerprint.read_text() != before


def test_systemd_units_and_stable_image() -> None:
    service = SERVICE.read_text()
    timer = TIMER.read_text()
    compose = (FILES / "compose.yml").read_text()
    assert "Type=oneshot" in service
    assert "WorkingDirectory=%h" in service
    assert "ExecStart=%h/bin/check-ai-agent-devcontainer" in service
    assert "OnActiveSec=5min" in timer
    assert "OnUnitActiveSec=1h" in timer
    assert "WantedBy=timers.target" in timer
    assert "image: ai-agent-devcontainer" in compose


def load_deploy(monkeypatch: pytest.MonkeyPatch, systemd_user_manager_available: bool) -> dict[str, list[dict[str, Any]]]:
    calls: dict[str, list[dict[str, Any]]] = {"files": [], "server": [], "systemd": []}

    class FakeHost:
        data = SimpleNamespace(ai_agent_devcontainer={"enabled": True})

        def get_fact(self, fact: object, command: str) -> str:
            return "available" if systemd_user_manager_available else ""

    class FakeLocal:
        def include(self, path: str) -> None:
            return None

    class Operations:
        def __init__(self, name: str):
            self.name = name

        def __getattr__(self, operation: str) -> Any:
            def record(*args: object, **kwargs: Any) -> None:
                calls[self.name].append({"operation": operation, "args": args, "kwargs": kwargs})

            return record

    pyinfra = cast(Any, ModuleType("pyinfra"))
    pyinfra.host = FakeHost()
    pyinfra.local = FakeLocal()
    facts = cast(Any, ModuleType("pyinfra.facts"))
    facts_files = cast(Any, ModuleType("pyinfra.facts.files"))
    facts_files.Directory = object
    facts_server = cast(Any, ModuleType("pyinfra.facts.server"))
    facts_server.Command = object
    operations = cast(Any, ModuleType("pyinfra.operations"))
    operations.files = Operations("files")
    operations.server = Operations("server")
    operations.systemd = Operations("systemd")
    filesystem = cast(Any, ModuleType("operations.filesystem"))
    filesystem.DEPLOYS_DIR = "deploys"
    user = cast(Any, ModuleType("operations.user"))
    user.get_user_name = lambda: "developer"
    for name, module in {
        "pyinfra": pyinfra,
        "pyinfra.facts": facts,
        "pyinfra.facts.files": facts_files,
        "pyinfra.facts.server": facts_server,
        "pyinfra.operations": operations,
        "operations.filesystem": filesystem,
        "operations.user": user,
    }.items():
        monkeypatch.setitem(sys.modules, name, module)

    runpy.run_path(str(DEPLOY), run_name="ai_agent_devcontainer_deploy")
    return calls


def test_deploy_installs_and_enables_systemd_user_units_when_manager_is_available(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = load_deploy(monkeypatch, True)
    file_calls = calls["files"]
    assert any(call["kwargs"].get("path", "").endswith("/.config/systemd/user") for call in file_calls)
    assert {call["kwargs"].get("dest") for call in file_calls} >= {
        "/home/developer/.config/systemd/user/check-ai-agent-devcontainer.service",
        "/home/developer/.config/systemd/user/check-ai-agent-devcontainer.timer",
    }
    assert calls["systemd"] == [
        {
            "operation": "service",
            "args": (),
            "kwargs": {
                "name": "Enable and start check-ai-agent-devcontainer timer",
                "service": "check-ai-agent-devcontainer.timer",
                "user_mode": True,
                "daemon_reload": True,
                "enabled": True,
                "running": True,
            },
        }
    ]


def test_deploy_skips_systemd_user_integration_when_manager_is_unavailable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = load_deploy(monkeypatch, False)
    assert any(call["kwargs"].get("dest", "").endswith("/bin/check-ai-agent-devcontainer") for call in calls["files"])
    assert not any(
        ".config/systemd/user" in call["kwargs"].get("path", "")
        or ".config/systemd/user" in call["kwargs"].get("dest", "")
        for call in calls["files"]
    )
    assert calls["systemd"] == []

import os
import subprocess
from pathlib import Path

FILES = Path(__file__).parents[1] / "deploys/development_tools/ai_agent_devcontainer/files"
CHECK = FILES / "check-ai-agent-devcontainer.sh"
INPUTS = ("Dockerfile", "compose.yml", "devcontainer.json", "init-home.sh")
SERVICE = FILES / "check-ai-agent-devcontainer.service"
TIMER = FILES / "check-ai-agent-devcontainer.timer"


def setup(tmp_path: Path) -> tuple[Path, Path, Path]:
    home = tmp_path / "home"
    config_dir = home / "projects/provision-machines/deploys/development_tools/ai_agent_devcontainer/files"
    config_dir.mkdir(parents=True)
    for name in INPUTS:
        (config_dir / name).write_text((FILES / name).read_text())
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    docker = bin_dir / "docker"
    docker.write_text('#!/bin/bash\nprintf "%s\\n" "$*" >> "$DOCKER_LOG"\n')
    docker.chmod(0o755)
    log = tmp_path / "docker.log"
    log.touch()
    return home, bin_dir, log


def run_check(tmp_path: Path, home: Path, bin_dir: Path, log: Path) -> subprocess.CompletedProcess[str]:
    env = os.environ | {
        "HOME": str(home),
        "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
        "DOCKER_LOG": str(log),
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
    assert log.read_text() == ""
    assert "up to date" in result.stdout
    assert fingerprint.read_text() == before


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

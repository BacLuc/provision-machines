import ast
import importlib.util
import json
import os
import subprocess
import time
from pathlib import Path

FILES = Path(__file__).parents[1] / "deploys/development_tools/ai_agent_devcontainer/files"
CHECK = FILES / "check-ai-agent-devcontainer.sh"
INPUTS = ("Dockerfile", "compose.yml", "devcontainer.json", "init-home.sh")
SERVICE = FILES / "ai-agent-devcontainer-check.service"
TIMER = FILES / "ai-agent-devcontainer-check.timer"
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
        "#!/bin/bash\n"
        'printf "%s\\n" "$*" >> "$DOCKER_LOG"\n'
        'if [[ "$1" == "image" && "$2" == "inspect" ]]; then\n'
        '  [[ -f "$DOCKER_IMAGE" ]]\n'
        "  exit\n"
        "fi\n"
        'if [[ "$1" == "compose" ]]; then\n'
        '  touch "$DOCKER_IMAGE"\n'
        "fi\n"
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

_SCRIPT = Path(__file__).parents[1] / "scripts/update-us-ai-models.py"
_spec = importlib.util.spec_from_file_location("update_us_ai_models", _SCRIPT)
assert _spec is not None
assert _spec.loader is not None
mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(mod)


def run_launcher(
    tmp_path: Path,
    port: str,
    devcontainer_exit: int = 0,
    curl_mode: str = "fail",
    devcontainer_lifecycle: str = "exits",
    open_exit: int = 0,
    wait_timeout: str = "",
) -> subprocess.CompletedProcess[str]:
    config_dir = tmp_path / "projects/provision-machines/deploys/development_tools/ai_agent_devcontainer/files"
    config_dir.mkdir(parents=True)
    for name in INPUTS:
        (config_dir / name).write_text((FILES / name).read_text())
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    (fake_bin / "docker").write_text(
        "#!/bin/sh\n"
        'if [ "$1" = image ] && [ "$2" = inspect ]; then exit 0; fi\n'
        'if [ "$1" = compose ]; then exit 0; fi\n'
        "exit 1\n"
    )
    devcontainer_log = tmp_path / "devcontainer.log"
    (fake_bin / "git").write_text('#!/bin/sh\ncase "$1" in config) echo test;; esac\n')
    (fake_bin / "openssl").write_text("#!/bin/sh\nprintf password\n")
    (fake_bin / "nc").write_text("#!/bin/sh\nexit 1\n")
    (fake_bin / "open").write_text(f"#!/bin/sh\nexit {open_exit}\n")
    if curl_mode == "ready":
        curl_result = (
            'printf \'%s\\n\' "$*" >> "$CURL_LOG"; '
            'case "$*" in *api/model*) printf \'{"location":{},"data":[{"id":"model"}]}\';; *api/pair*) printf \'{"code":"pair-code_123"}\';; *) exit 1;; esac\n'
        )
    elif curl_mode == "empty-model":
        curl_result = (
            'printf \'%s\\n\' "$*" >> "$CURL_LOG"; '
            'case "$*" in *api/model*) printf \'{"location":{},"data":[]}\';; *api/pair*) printf \'{"code":"pair-code_123"}\';; *) exit 1;; esac\n'
        )
    elif curl_mode == "config-only":
        curl_result = (
            'printf \'%s\\n\' "$*" >> "$CURL_LOG"; '
            'case "$*" in *api/config*) printf \'{"ok":true}\';; *) exit 1;; esac\n'
        )
    elif curl_mode == "pair-fail":
        curl_result = 'case "$*" in *api/model*) printf \'{"location":{},"data":[{"id":"model"}]}\';; *) exit 1;; esac\n'
    elif curl_mode == "pair-malformed":
        curl_result = "case \"$*\" in *api/model*) printf '{\"location\":{},\"data\":[{\"id\":\"model\"}]}';; *) printf 'not-json';; esac\n"
    elif curl_mode == "pair-invalid-code":
        curl_result = (
            'case "$*" in *api/model*) printf \'{"location":{},"data":[{"id":"model"}]}\';; *) printf \'{"code":"bad code"}\';; esac\n'
        )
    else:
        curl_result = "exit 1\n"
    (fake_bin / "curl").write_text(f"#!/bin/sh\n{curl_result}")
    (fake_bin / "devcontainer").write_text(
        '#!/bin/sh\nprintf \'%s\\n\' "$1" >> "$DEVCONTAINER_LOG"\n'
        'if [ "$1" = up ]; then printf \'%s\\n\' "$$" > "$DEVCONTAINER_PID_FILE"; '
        "printf 'startup output\\n'; "
        f"if [ {devcontainer_exit} -ne 0 ]; then exit {devcontainer_exit}; fi; "
        f'if [ "{devcontainer_lifecycle}" = exits ]; then exit 0; fi; '
        f'if [ "{devcontainer_lifecycle}" = hangs ]; then while :; do :; done; fi; '
        f'if [ "{devcontainer_lifecycle}" = ignores-term ]; then trap "" TERM; while :; do sleep 1; done; fi; '
        f'if [ "{curl_mode}" = timeout ]; then while :; do :; done; else sleep 2; fi; fi\n'
        f'if [ "$1" = down ] && [ "{devcontainer_lifecycle}" = down-ignores-term ]; then trap "" TERM; while :; do sleep 1; done; fi\n'
    )
    for command in fake_bin.iterdir():
        command.chmod(0o755)
    env = os.environ | {
        "HOME": str(tmp_path),
        "PATH": f"{fake_bin}:{os.environ['PATH']}",
        "OPENCODE_PORT": port,
        "ai_agent_devcontainer_open_url": "true",
        "DEVCONTAINER_LOG": str(devcontainer_log),
        "DEVCONTAINER_PID_FILE": str(tmp_path / "devcontainer.pid"),
        "CURL_LOG": str(tmp_path / "curl.log"),
        "DEVCONTAINER_WAIT_TIMEOUT": "1",
    }
    if wait_timeout:
        env["DEVCONTAINER_WAIT_TIMEOUT"] = wait_timeout
    if curl_mode == "timeout":
        (fake_bin / "curl").write_text('#!/bin/sh\nprintf \'%s\\n\' "$*" >> "$CURL_LOG"\n/usr/bin/sleep 0.8\nexit 1\n')
    return subprocess.run([str(LAUNCHER)], cwd=tmp_path, env=env, text=True, capture_output=True, timeout=8)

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
    assert "TimeoutStartSec=0" in service
    assert "ExecStart=%h/bin/check-ai-agent-devcontainer" in service
    assert "OnCalendar=*-*-* 06:00:00" in timer
    assert "RandomizedDelaySec=3600" in timer
    assert "Persistent=true" in timer
    assert "WantedBy=timers.target" in timer
    assert "image: ai-agent-devcontainer" in compose


def test_deploy_gates_user_systemd_configuration() -> None:
    deploy = ast.parse(
        (Path(__file__).parents[1] / "deploys/development_tools/ai_agent_devcontainer/deploy.py").read_text()
    )
    gated_if = next(
        node
        for node in ast.walk(deploy)
        if isinstance(node, ast.If) and "user_systemd_available" in ast.unparse(node.test)
    )
    systemd_call = next(
        node
        for node in ast.walk(gated_if)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "service"
        and any(keyword.arg == "user_mode" and ast.literal_eval(keyword.value) is True for keyword in node.keywords)
    )
    assert isinstance(systemd_call.func, ast.Attribute)
    assert isinstance(systemd_call.func.value, ast.Name)
    assert systemd_call.func.value.id == "systemd"
    destinations = [
        ast.unparse(keyword)
        for node in ast.walk(gated_if)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "put"
        for keyword in node.keywords
        if keyword.arg == "dest"
    ]
    assert destinations
    assert all(".config/systemd/user" in destination for destination in destinations)


def test_invalid_port_fails_before_startup(tmp_path: Path) -> None:
    result = run_launcher(tmp_path, "80")

    assert result.returncode != 0
    assert "valid port number" in result.stderr


def test_dockerfile_uses_user_opencode_config_overlay() -> None:
    dockerfile = DOCKERFILE.read_text()

    assert "ENV OPENCODE_CONFIG=/home/codespace/.config/opencode/untracked-config.jsonc" in dockerfile
    assert "ENV OPENCODE_CONFIG=/home/codespace/.config/opencode/opencode.jsonc" not in dockerfile


def test_invalid_wait_timeout_fails_before_startup(tmp_path: Path) -> None:
    result = run_launcher(tmp_path, "4096", wait_timeout="not-a-number")

    assert result.returncode != 0
    assert "DEVCONTAINER_WAIT_TIMEOUT must be a nonnegative integer" in result.stderr
    assert not (tmp_path / "devcontainer.log").exists()


def test_failed_devcontainer_up_fails_promptly(tmp_path: Path) -> None:
    result = run_launcher(tmp_path, "4096", devcontainer_exit=1, wait_timeout="30")

    assert result.returncode != 0
    assert "devcontainer failed to start" in result.stderr
    assert (tmp_path / "devcontainer.log").read_text().splitlines() == ["up", "down"]


def test_pairing_failure_cleans_up_devcontainer(tmp_path: Path) -> None:
    result = run_launcher(tmp_path, "4096", curl_mode="pair-fail")

    assert result.returncode != 0
    assert "could not request pairing code" in result.stderr
    assert (tmp_path / "devcontainer.log").read_text().splitlines() == ["up", "down"]


def test_authenticated_pairing_returns_code_and_keeps_devcontainer(tmp_path: Path) -> None:
    result = run_launcher(tmp_path, "4096", curl_mode="ready")

    assert result.returncode == 0
    assert result.stdout.strip().endswith("http://localhost:4096/auth/connect/pair-code_123")
    assert (tmp_path / "devcontainer.log").read_text().splitlines() == ["up"]
    assert all("-u opencode:password" in line for line in (tmp_path / "curl.log").read_text().splitlines())


def test_empty_model_catalog_is_not_ready_or_paired(tmp_path: Path) -> None:
    result = run_launcher(tmp_path, "4096", curl_mode="empty-model")

    assert result.returncode != 0
    assert "timed out waiting" in result.stderr
    curl_log = (tmp_path / "curl.log").read_text()
    assert "api/model" in curl_log
    assert "api/pair" not in curl_log


def test_populated_model_catalog_is_ready_and_paired(tmp_path: Path) -> None:
    result = run_launcher(tmp_path, "4096", curl_mode="ready")

    assert result.returncode == 0
    assert result.stdout.strip().endswith("http://localhost:4096/auth/connect/pair-code_123")
    curl_log = (tmp_path / "curl.log").read_text()
    assert "api/model" in curl_log
    assert "api/pair" in curl_log


def test_zero_wait_timeout_still_attempts_readiness(tmp_path: Path) -> None:
    result = run_launcher(tmp_path, "4096", curl_mode="ready", wait_timeout="0")

    assert result.returncode == 0
    assert result.stdout.strip().endswith("http://localhost:4096/auth/connect/pair-code_123")
    curl_log = (tmp_path / "curl.log").read_text()
    assert "api/model" in curl_log
    assert "api/pair" in curl_log


def test_open_failure_does_not_fail_startup(tmp_path: Path) -> None:
    result = run_launcher(tmp_path, "4096", curl_mode="ready", open_exit=1)

    assert result.returncode == 0
    assert result.stdout.strip().endswith("http://localhost:4096/auth/connect/pair-code_123")
    assert (tmp_path / "devcontainer.log").read_text().splitlines() == ["up"]


def test_readiness_timeout_cleans_up_and_reaps_devcontainer(tmp_path: Path) -> None:
    result = run_launcher(tmp_path, "4096", curl_mode="timeout")

    assert result.returncode != 0
    assert "timed out waiting" in result.stderr
    assert "raise DEVCONTAINER_WAIT_TIMEOUT" in result.stderr
    assert "startup output" in result.stderr
    assert (tmp_path / "devcontainer.log").read_text().splitlines() == ["up", "down"]


def test_readiness_timeout_caps_request_to_absolute_deadline(tmp_path: Path) -> None:
    started = time.monotonic()
    result = run_launcher(tmp_path, "4096", curl_mode="timeout", wait_timeout="1")

    assert result.returncode != 0
    assert time.monotonic() - started < 3
    assert "--max-time 1" in (tmp_path / "curl.log").read_text()


def test_config_readiness_does_not_bypass_model_readiness(tmp_path: Path) -> None:
    result = run_launcher(tmp_path, "4096", curl_mode="config-only")

    assert result.returncode != 0
    assert "timed out waiting" in result.stderr
    curl_log = (tmp_path / "curl.log").read_text()
    assert "api/model" in curl_log
    assert "api/pair" not in curl_log


def test_cleanup_escalates_when_devcontainer_ignores_sigterm(tmp_path: Path) -> None:
    started = time.monotonic()
    result = run_launcher(tmp_path, "4096", curl_mode="pair-fail", devcontainer_lifecycle="ignores-term")

    assert result.returncode != 0
    assert time.monotonic() - started < 7
    assert (tmp_path / "devcontainer.log").read_text().splitlines() == ["up", "down"]


def test_cleanup_bounds_devcontainer_down_when_it_ignores_sigterm(tmp_path: Path) -> None:
    started = time.monotonic()
    result = run_launcher(tmp_path, "4096", curl_mode="pair-fail", devcontainer_lifecycle="down-ignores-term")

    assert result.returncode != 0
    assert time.monotonic() - started < 7
    assert (tmp_path / "devcontainer.log").read_text().splitlines() == ["up", "down"]


def test_ready_long_lived_devcontainer_returns_without_cleanup(tmp_path: Path) -> None:
    result = run_launcher(tmp_path, "4096", curl_mode="ready", devcontainer_lifecycle="hangs")

    assert result.returncode == 0
    assert result.stdout.strip().endswith("http://localhost:4096/auth/connect/pair-code_123")
    assert (tmp_path / "devcontainer.log").read_text().splitlines() == ["up"]
    os.kill(int((tmp_path / "devcontainer.pid").read_text()), 15)


def test_completed_devcontainer_up_waits_for_readiness(tmp_path: Path) -> None:
    result = run_launcher(tmp_path, "4096", curl_mode="timeout", devcontainer_lifecycle="exits")

    assert result.returncode != 0
    assert "timed out waiting" in result.stderr
    assert "devcontainer failed to start" not in result.stderr


def test_malformed_pairing_response_cleans_up_devcontainer(tmp_path: Path) -> None:
    result = run_launcher(tmp_path, "4096", curl_mode="pair-malformed")

    assert result.returncode != 0
    assert "could not extract pairing code" in result.stderr
    assert (tmp_path / "devcontainer.log").read_text().splitlines() == ["up", "down"]


def test_invalid_pairing_code_cleans_up_devcontainer(tmp_path: Path) -> None:
    result = run_launcher(tmp_path, "4096", curl_mode="pair-invalid-code")

    assert result.returncode != 0
    assert "could not extract pairing code" in result.stderr
    assert (tmp_path / "devcontainer.log").read_text().splitlines() == ["up", "down"]


def test_tracked_configs_use_consistent_v1_format() -> None:
    for name in ("opencode.jsonc", "untracked-config.example.jsonc"):
        config = json.loads(mod.normalize_jsonc((FILES / "opencode" / name).read_text()))
        assert "provider" in config
        assert "providers" not in config
        pending = [config]
        while pending:
            node = pending.pop()
            if isinstance(node, dict):
                assert "package" not in node
                assert "settings" not in node
                pending.extend(node.values())
            elif isinstance(node, list):
                pending.extend(node)

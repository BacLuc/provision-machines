import hashlib
import importlib.util
import json
import os
import re
import signal
import subprocess
import time
import urllib.request
from pathlib import Path
from typing import TypedDict, cast

import pytest

ROOT = Path(__file__).parents[1]
FILES = ROOT / "deploys/development_tools/ai_agent_devcontainer/files"
START = FILES / "start-ai-agent-devcontainer.sh"
SHELL = FILES / "shell-ai-agent-devcontainer.sh"


class CommandCall(TypedDict):
    command: list[str]
    project: str | None
    working_dir: str | None


def project_name(workspace: Path) -> str:
    suffix = hashlib.sha256(str(workspace.resolve()).encode()).hexdigest()[:8]
    return f"ai_devcontainer_workspaces_workspace_{suffix}"


def test_persistent_workspace_keeps_existing_project_name(tmp_path: Path) -> None:
    bin_dir, log = fake_commands(tmp_path)
    env = environment(tmp_path, bin_dir, log)
    workspace = tmp_path / "projects" / "my-repo"
    workspace.mkdir(parents=True)

    subprocess.run(
        ["bash", str(START), "--workspace-dir", str(workspace), "--down"],
        check=True,
        env=env,
        capture_output=True,
        text=True,
    )

    compose = next(call for call in calls(log) if call["command"][:1] == ["compose"])
    assert compose["command"][2] == "ai_devcontainer_workspaces_my-repo"
    assert Path(env["HOME"], ".config/ai-agent-devcontainer/port_map").read_text().split()[0] == "/workspaces/my-repo"


def fake_commands(tmp_path: Path) -> tuple[Path, Path]:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    log = tmp_path / "calls.jsonl"
    docker = bin_dir / "docker"
    docker.write_text(
        "#!/usr/bin/env python3\n"
        "import json, os, sys\n"
        "with open(os.environ['CALL_LOG'], 'a') as log:\n"
        "    log.write(json.dumps({'command': sys.argv[1:], 'project': os.environ.get('COMPOSE_PROJECT_NAME'), 'working_dir': os.environ.get('WORKING_DIR')}) + '\\n')\n"
        "if 'ps' in sys.argv and sys.argv[1] in ('ps', 'compose'):\n"
        "    if '--status' in sys.argv:\n"
        "        checks_file = os.environ.get('SERVICE_CHECKS_FILE')\n"
        "        checks = 0\n"
        "        if checks_file:\n"
        "            checks = int(open(checks_file).read()) if os.path.exists(checks_file) else 0\n"
        "            with open(checks_file, 'w') as checks_log:\n"
        "                checks_log.write(str(checks + 1))\n"
        "        running = os.environ.get('SERVICE_RUNNING') == '1' or (\n"
        "            os.environ.get('SERVICE_RUNNING') == 'delayed'\n"
        "            and checks >= int(os.environ.get('READY_AFTER', '0'))\n"
        "        )\n"
        "        print('devcontainer' if running else '')\n"
        "    else:\n"
        "        print('container-id')\n"
    )
    docker.chmod(0o755)
    devcontainer = bin_dir / "devcontainer"
    devcontainer.write_text(
        "#!/usr/bin/env python3\n"
        "import json, os, sys, time\n"
        "with open(os.environ['CALL_LOG'], 'a') as log:\n"
        "    log.write(json.dumps({'command': sys.argv[1:], 'project': os.environ.get('COMPOSE_PROJECT_NAME'), 'working_dir': os.environ.get('WORKING_DIR')}) + '\\n')\n"
        "if sys.argv[1:2] == ['up']:\n"
        "    time.sleep(float(os.environ.get('UP_SLEEP', '30')))\n"
    )
    devcontainer.chmod(0o755)
    curl = bin_dir / "curl"
    curl.write_text(
        "#!/usr/bin/env python3\n"
        "import json, os, sys\n"
        "with open(os.environ['CALL_LOG'], 'a') as log:\n"
        "    log.write(json.dumps({'command': sys.argv[1:], 'project': None}) + '\\n')\n"
"if '-X' in sys.argv and 'POST' in sys.argv:\n"
"    print('{\"code\":\"test-code\"}')\n"
"raise SystemExit(0 if os.environ.get('CURL_SUCCEEDS') == '1' else 1)\n"
    )
    nc = bin_dir / "nc"
    nc.write_text("#!/usr/bin/env bash\nexit 1\n")
    nc.chmod(0o755)
    curl.chmod(0o755)
    git = bin_dir / "git"
    git.write_text(
        "#!/usr/bin/env python3\n"
        "import sys\n"
        "print({'name': 'user.name', 'email': 'user.email'}.get(sys.argv[-1], ''))\n"
    )
    git.chmod(0o755)
    open_command = bin_dir / "open"
    open_command.write_text(
        "#!/usr/bin/env python3\n"
        "import json, os, sys\n"
        "with open(os.environ['CALL_LOG'], 'a') as log:\n"
        "    log.write(json.dumps({'command': ['open', *sys.argv[1:]], 'project': None}) + '\\n')\n"
    )
    open_command.chmod(0o755)
    return bin_dir, log


def environment(tmp_path: Path, bin_dir: Path, log: Path) -> dict[str, str]:
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    return {
        **os.environ,
        "HOME": str(home),
        "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
        "CALL_LOG": str(log),
        "ai_agent_devcontainer_open_url": "false",
    }


def calls(log: Path) -> list[CommandCall]:
    return [cast(CommandCall, json.loads(line)) for line in log.read_text().splitlines()]


def test_explicit_down_uses_compose_without_removing_volumes(tmp_path: Path) -> None:
    bin_dir, log = fake_commands(tmp_path)
    env = environment(tmp_path, bin_dir, log)
    workspace = tmp_path / "checkout" / "workspace"
    workspace.mkdir(parents=True)

    subprocess.run(
        ["bash", str(START), "--workspace-dir", str(workspace), "--down"],
        check=True,
        env=env,
        capture_output=True,
        text=True,
    )

    actual = calls(log)
    compose = next(call for call in actual if call["command"][-1:] == ["down"])
    assert compose["command"] == [
        "compose",
        "-p",
        project_name(workspace),
        "-f",
        f"{env['HOME']}/projects/provision-machines/deploys/development_tools/ai_agent_devcontainer/files/compose.yml",
        "down",
    ]
    assert "-v" not in compose["command"]
    assert "--volumes" not in compose["command"]
    assert not any(call["command"][:1] == ["up"] for call in actual)


def test_signal_cleanup_uses_same_compose_project_without_volume_removal(
    tmp_path: Path,
) -> None:
    bin_dir, log = fake_commands(tmp_path)
    env = environment(tmp_path, bin_dir, log)
    workspace = tmp_path / "checkout" / "workspace"
    workspace.mkdir(parents=True)
    process = subprocess.Popen(
        ["bash", str(START), "--workspace-dir", str(workspace)],
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        if log.exists() and any(call["command"][:1] == ["up"] for call in calls(log)):
            break
        time.sleep(0.02)
    else:
        process.kill()
        raise AssertionError("devcontainer up was not called")

    process.send_signal(signal.SIGTERM)
    process.communicate(timeout=10)

    actual = calls(log)
    up = next(call for call in actual if call["command"][:1] == ["up"])
    compose = next(call for call in actual if call["command"][-1:] == ["down"])
    assert up["project"] == project_name(workspace)
    assert compose["project"] == up["project"]
    assert compose["command"][-1] == "down"
    assert "-v" not in compose["command"]
    assert "--volumes" not in compose["command"]


def test_same_basename_workspaces_have_distinct_projects_and_helper_lookup(
    tmp_path: Path,
) -> None:
    bin_dir, log = fake_commands(tmp_path)
    env = environment(tmp_path, bin_dir, log)
    workspaces = [tmp_path / "first" / "workspace", tmp_path / "second" / "workspace"]
    expected = []
    ports = []
    processes = []
    for workspace in workspaces:
        workspace.mkdir(parents=True)
        processes.append(
            subprocess.Popen(
                ["bash", str(START), "--workspace-dir", str(workspace)],
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
        )
        deadline = time.monotonic() + 5
        mapping = Path(env["HOME"], ".config/ai-agent-devcontainer/port_map")
        while time.monotonic() < deadline and (
            not mapping.exists()
            or not any(line.startswith(str(workspace) + " ") for line in mapping.read_text().splitlines())
            or not log.exists()
            or not any(
                call["command"][:1] == ["up"] and call["project"] == project_name(workspace) for call in calls(log)
            )
        ):
            time.sleep(0.01)
        assert mapping.exists()
        expected.append(project_name(workspace))
        ports.append(
            next(line.split()[1] for line in mapping.read_text().splitlines() if line.startswith(str(workspace) + " "))
        )

    assert expected[0] != expected[1]
    assert ports[0] != ports[1]
    for workspace, project in zip(workspaces, expected, strict=True):
        subprocess.run(
            ["bash", str(SHELL)],
            check=True,
            cwd=workspace,
            env=env,
            capture_output=True,
            text=True,
        )
        latest = calls(log)[-2]
        assert latest["command"][0] == "ps"
        assert f"label=com.docker.compose.project={project}" in latest["command"]
    for process in processes:
        process.send_signal(signal.SIGTERM)
        process.communicate(timeout=5)
    assert not Path(env["HOME"], ".config/ai-agent-devcontainer/port_map").read_text().strip()


def test_temporary_workspace_start_and_down_use_same_identity_and_remove_mapping(
    tmp_path: Path,
) -> None:
    bin_dir, log = fake_commands(tmp_path)
    env = environment(tmp_path, bin_dir, log)
    workspace = tmp_path / "clone" / "workspace"
    workspace.mkdir(parents=True)
    env.update(OPENCODE_PORT="", SERVICE_RUNNING="1", CURL_SUCCEEDS="1", UP_SLEEP="0.05")

    process = subprocess.Popen(
        ["bash", str(START), "--workspace-dir", str(workspace)],
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    deadline = time.monotonic() + 5
    mapping = Path(env["HOME"], ".config/ai-agent-devcontainer/port_map")
    while time.monotonic() < deadline and (
        not mapping.exists() or not log.exists() or not any(call["command"][:1] == ["up"] for call in calls(log))
    ):
        time.sleep(0.01)
    project = project_name(workspace)
    port = next(line.split()[1] for line in mapping.read_text().splitlines() if line.startswith(str(workspace) + " "))
    subprocess.run(
        ["bash", str(START), "--workspace-dir", str(workspace), "--down"],
        check=True,
        env=env,
        capture_output=True,
        text=True,
    )
    down = next(call for call in calls(log) if call["command"][-1:] == ["down"])
    up = next(call for call in calls(log) if call["command"][:1] == ["up"])
    readiness = next(call for call in calls(log) if call["command"][:1] == ["-s"])
    assert down["project"] == project
    assert up["working_dir"] == "/workspaces/workspace"
    assert readiness["command"][-1].endswith("/api/config")
    assert not mapping.read_text().strip()
    assert port.isdigit()
    process.communicate(timeout=5)


def test_temporary_workspace_mount_matches_readiness_path_and_persistent_default() -> None:
    compose = (FILES / "compose.yml").read_text()
    assert "target: /workspaces/${WORKSPACE_BASENAME}" in compose
    assert "working_dir: ${WORKING_DIR:-/workspaces}" in compose


def test_workspace_path_agrees_across_compose_devcontainer_json_and_start_script() -> None:
    compose = (FILES / "compose.yml").read_text()
    devcontainer = json.loads((FILES / "devcontainer.json").read_text())
    script = START.read_text()

    assert "target: /workspaces/${WORKSPACE_BASENAME}" in compose
    assert devcontainer["workspaceFolder"] == "/workspaces/${localWorkspaceFolderBasename}"
    assert 'WORKING_DIR="/workspaces/${WORKSPACE_BASENAME}"' in script
    assert '_${WORKSPACE_ID}"' not in script


def test_persistent_workspace_mount_and_working_directory_stay_at_basename(tmp_path: Path) -> None:
    bin_dir, log = fake_commands(tmp_path)
    env = environment(tmp_path, bin_dir, log)
    workspace = tmp_path / "projects" / "my-repo"
    workspace.mkdir(parents=True)
    env.update(OPENCODE_PORT="4097", CURL_SUCCEEDS="1", SERVICE_RUNNING="1", UP_SLEEP="2")

    subprocess.run(
        ["bash", str(START), "--workspace-dir", str(workspace)],
        check=True,
        env=env,
        capture_output=True,
        text=True,
        timeout=5,
    )

    up = next(call for call in calls(log) if call["command"][:1] == ["up"])
    assert up["working_dir"] == "/workspaces/my-repo"


def test_readiness_requires_own_running_service_and_response(tmp_path: Path) -> None:
    bin_dir, log = fake_commands(tmp_path)
    env = environment(tmp_path, bin_dir, log)
    workspace = tmp_path / "clone" / "workspace"
    workspace.mkdir(parents=True)
    env.update(OPENCODE_PORT="4097", CURL_SUCCEEDS="1", SERVICE_RUNNING="1", UP_SLEEP="2")
    result = subprocess.run(
        ["bash", str(START), "--workspace-dir", str(workspace)],
        env=env,
        capture_output=True,
        text=True,
        timeout=5,
    )
    assert result.returncode == 0
    ps = [call for call in calls(log) if call["command"][:2] == ["compose", "-p"] and "--status" in call["command"]]
    assert ps and all(call["project"] == project_name(workspace) for call in ps)
    subprocess.run(
        ["bash", str(START), "--workspace-dir", str(workspace), "--down"],
        check=True,
        env=env,
        capture_output=True,
        text=True,
    )


def test_same_basename_temporary_workspaces_have_distinct_readiness_urls(tmp_path: Path) -> None:
    bin_dir, log = fake_commands(tmp_path)
    env = environment(tmp_path, bin_dir, log)
    env["SERVICE_RUNNING"] = "1"
    mapping = Path(env["HOME"], ".config/ai-agent-devcontainer/port_map")
    urls: list[str] = []
    processes = []
    for workspace in (tmp_path / "one" / "workspace", tmp_path / "two" / "workspace"):
        workspace.mkdir(parents=True)
        processes.append(
            subprocess.Popen(
                ["bash", str(START), "--workspace-dir", str(workspace)],
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
        )
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and (
            not mapping.exists()
            or not any(line.startswith(str(workspace) + " ") for line in mapping.read_text().splitlines())
        ):
            time.sleep(0.01)
        assert mapping.exists()
        port = next(line.split()[1] for line in mapping.read_text().splitlines() if line.startswith(str(workspace) + " "))
        readiness = ""
        while time.monotonic() < deadline:
            checked = [
                call["command"][-1]
                for call in (calls(log) if log.exists() else [])
                    if call["command"][:1] == ["-s"] and f":{port}/api/config" in call["command"][-1]
            ]
            if checked:
                readiness = checked[0]
                break
            time.sleep(0.01)
        if not readiness:
            for process in processes:
                process.kill()
                process.communicate(timeout=5)
            raise AssertionError("readiness URL was not checked")
        urls.append(readiness)

    assert len(set(urls)) == 2
    for process in processes:
        process.send_signal(signal.SIGTERM)
        process.communicate(timeout=5)


def test_successful_devcontainer_exit_does_not_abort_readiness_polling(tmp_path: Path) -> None:
    bin_dir, log = fake_commands(tmp_path)
    env = environment(tmp_path, bin_dir, log)
    workspace = tmp_path / "clone" / "workspace"
    workspace.mkdir(parents=True)
    checks_file = tmp_path / "service-checks"
    env.update(
        OPENCODE_PORT="4097",
        CURL_SUCCEEDS="1",
        SERVICE_RUNNING="delayed",
        SERVICE_CHECKS_FILE=str(checks_file),
        READY_AFTER="2",
        UP_SLEEP="0",
    )

    result = subprocess.run(
        ["bash", str(START), "--workspace-dir", str(workspace)],
        env=env,
        capture_output=True,
        text=True,
        timeout=5,
    )

    assert result.returncode == 0, result.stderr
    assert int(checks_file.read_text()) >= 2


def test_startup_timeout_is_bounded_and_reports_project(tmp_path: Path) -> None:
    bin_dir, log = fake_commands(tmp_path)
    env = environment(tmp_path, bin_dir, log)
    workspace = tmp_path / "clone" / "workspace"
    workspace.mkdir(parents=True)
    env.update(DEVCONTAINER_START_TIMEOUT="0", CURL_SUCCEEDS="1", SERVICE_RUNNING="")
    result = subprocess.run(
        ["bash", str(START), "--workspace-dir", str(workspace)],
        env=env,
        capture_output=True,
        text=True,
        timeout=5,
    )
    assert result.returncode != 0
    assert project_name(workspace) in result.stderr
    assert "Timed out waiting" in result.stderr


def test_no_open_flag_suppresses_open_while_enabled_setting_opens(tmp_path: Path) -> None:
    bin_dir, log = fake_commands(tmp_path)
    env = environment(tmp_path, bin_dir, log)
    workspace = tmp_path / "clone" / "workspace"
    workspace.mkdir(parents=True)
    env.update(
        OPENCODE_PORT="4097",
        CURL_SUCCEEDS="1",
        SERVICE_RUNNING="1",
        UP_SLEEP="0.05",
        ai_agent_devcontainer_open_url="true",
    )

    subprocess.run(
        ["bash", str(START), "--workspace-dir", str(workspace), "--no-open"],
        check=True,
        env=env,
        capture_output=True,
        text=True,
        timeout=5,
    )
    assert not any(call["command"][:1] == ["open"] for call in calls(log))

    subprocess.run(
        ["bash", str(START), "--workspace-dir", str(workspace)],
        check=True,
        env=env,
        capture_output=True,
        text=True,
        timeout=5,
    )
    opened = [call for call in calls(log) if call["command"][:1] == ["open"]]
    assert len(opened) == 1
    assert opened[0]["command"][1] == "http://localhost:4097/auth/connect/test-code"


def test_open_url_is_controlled_by_a_single_setting_variable() -> None:
    text = START.read_text()
    variables = set(re.findall(r"\b[A-Za-z_][A-Za-z0-9_]*open_url[A-Za-z0-9_]*\b", text))
    assert variables == {"ai_agent_devcontainer_open_url"}
    guards = [line.strip() for line in text.splitlines() if line.strip().startswith("if [[")]
    guards = [line for line in guards if re.search(r"open_url|no_open", line, re.IGNORECASE)]
    assert len(guards) == 1
    assert re.findall(r"\$\{?([A-Za-z_][A-Za-z0-9_]*)", guards[0]) == ["ai_agent_devcontainer_open_url"]
    branch = text.split("--no-open)", 1)[1].split(";;", 1)[0]
    assert re.findall(r"^\s*([A-Za-z_][A-Za-z0-9_]*)=", branch, re.MULTILINE) == ["ai_agent_devcontainer_open_url"]


def test_gh_wrapper_is_not_duplicated_and_comes_from_one_pinned_source() -> None:
    assert not list(FILES.glob("*gh*wrapper*"))
    dockerfile = (FILES / "Dockerfile").read_text()
    pinned = "https://raw.githubusercontent.com/bacluc-agent/agent-runner/2def6d1781adbbf87f3428c2931447404fed86cd/scripts/gh_cli_wrapper.py"
    sources = re.findall(
        r"https://raw\.githubusercontent\.com/[^/\s]+/[^/\s]+/[0-9a-f]{40}/scripts/gh_cli_wrapper\.py",
        dockerfile,
    )
    assert sources == [pinned]
    assert len(re.findall(r"https://raw\.githubusercontent\.com/\S*gh_cli_wrapper\.py", dockerfile)) == 1
    assert "real-gh" in dockerfile
    assert "ln -sf" in dockerfile


def test_pinned_gh_wrapper_enforces_owned_orgs_and_merge_guards(tmp_path: Path) -> None:
    dockerfile = (FILES / "Dockerfile").read_text()
    url = re.findall(
        r"https://raw\.githubusercontent\.com/[^/\s]+/[^/\s]+/[0-9a-f]{40}/scripts/gh_cli_wrapper\.py",
        dockerfile,
    )[0]
    source = tmp_path / "gh_cli_wrapper.py"
    source.write_text(urllib.request.urlopen(url, timeout=15).read().decode())
    spec = importlib.util.spec_from_file_location("pinned_gh_cli_wrapper", source)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    owned_repo = module.owned_repo
    owned_repo("bacluc-agent-org/agent-runner")
    owned_repo("BacLuc/provision-machines")
    with pytest.raises(ValueError):
        owned_repo("ecamp/ecamp3")
    validate_pr = module.validate_pr
    validate_pr(["merge", "1", "-R", "BacLuc/provision-machines"])
    with pytest.raises(ValueError):
        validate_pr(["merge", "1"])
    with pytest.raises(ValueError):
        validate_pr(["merge", "1", "-R", "ecamp/ecamp3"])
    validate_api = module.validate_api
    with pytest.raises(ValueError):
        validate_api(["repos/ecamp/ecamp3/issues/1/comments", "-XPOST", "-fbody=x"])

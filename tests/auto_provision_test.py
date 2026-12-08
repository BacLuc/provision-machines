import os
import signal
import socket
import subprocess
import time
from pathlib import Path
from tempfile import TemporaryDirectory

_DEPLOY = Path(__file__).parents[1] / "deploys" / "auto_provision"


def test_deploy_uses_jinja_templates_and_disabled_cleanup() -> None:
    deploy = (_DEPLOY / "deploy.py").read_text()

    assert "files.template(" in deploy
    assert 'path=f"/etc/systemd/system/{filename}"' in deploy
    assert "running=False" in deploy


def test_deploy_installs_no_sudoers_rule_and_removes_stale_ones() -> None:
    deploy = (_DEPLOY / "deploy.py").read_text()
    files = {path.name for path in (_DEPLOY / "files").iterdir()}

    assert "auto-provision.sudoers" not in files
    assert "NOPASSWD" not in deploy
    assert 'mode="0440"' not in deploy
    assert "visudo" not in deploy
    assert 'path="/etc/sudoers.d/auto-provision"' in deploy
    assert deploy.count("present=False") >= 2


def test_deploy_manages_a_root_owned_checkout_outside_ci() -> None:
    deploy = (_DEPLOY / "deploy.py").read_text()

    assert "f\"git clone {auto_provision['repo_url']} {context['checkout_dir']}\"" in deploy
    assert "f\"chown -R root:root {context['checkout_dir']}\"" in deploy
    assert 'name="Restrict auto-provision checkout to root"' in deploy
    assert 'in_ci = auto_provision["ci_environment"] == "true"' in deploy
    assert "if not in_ci:" in deploy


def test_deploy_provisions_the_sudo_password_for_the_runner() -> None:
    deploy = (_DEPLOY / "deploy.py").read_text()

    assert 'auto_provision["sudo_password"] or os.environ.get("SUDO_PASSWORD") or ""' in deploy
    assert 'path="/etc/auto-provision"' in deploy
    assert 'dest="/etc/auto-provision/env"' in deploy
    assert 'mode="600"' in deploy
    assert "SUDO_PASSWORD={shlex.quote(sudo_password)}" in deploy
    assert "if sudo_password:" not in deploy
    assert deploy.count('dest="/etc/auto-provision/env"') == 1
    assert 'name="Remove auto-provision sudo password file"' in deploy


def test_default_configuration_is_disabled_and_laptop_safe() -> None:
    configuration = (Path(__file__).parents[1] / "group_data" / "all.py").read_text()

    start = configuration.index("auto_provision = {")
    end = configuration.index("}\n", start) + 2
    values = configuration[start:end]
    assert '"enabled": False' in values
    assert '"ci_environment": ""' in values
    assert '"repo_url"' in values
    assert ".local/var/auto-provision" in values
    assert ".local/var/provision-machines" in values
    assert '"on_calendar": "Sun *-*-* 12:00:00"' in values
    assert '"notify_on_calendar": "Sun *-*-* 10:00:00"' in values

    ci_configuration = (Path(__file__).parents[1] / "group_data" / "ci.py").read_text()
    ci_start = ci_configuration.index("auto_provision = {")
    ci_end = ci_configuration.index("}\n", ci_start) + 2
    ci_values = ci_configuration[ci_start:ci_end]
    assert '"ci_environment": "true"' in ci_values
    assert '"/home/runner/work/provision-machines/provision-machines"' in ci_values


def test_templates_configure_calendars_user_home_without_redundant_journald() -> None:
    service = (_DEPLOY / "files" / "auto-provision.service").read_text()
    notify_service = (_DEPLOY / "files" / "auto-provision-notify.service").read_text()
    timer = (_DEPLOY / "files" / "auto-provision.timer").read_text()
    notify_timer = (_DEPLOY / "files" / "auto-provision-notify.timer").read_text()

    assert "User={{ provision_user }}" in service
    assert "EnvironmentFile=-/etc/auto-provision/env" in service
    assert "ExecStart=/usr/local/bin/auto-provision-runner" in service
    assert "sudo" not in service
    assert "Environment=CI={{ ci_environment }}" in service
    assert "StandardOutput=journal" not in service
    assert "StandardError=journal" not in service
    assert "StandardOutput=journal" not in notify_service
    assert "StandardError=journal" not in notify_service
    assert "ConditionACPower=true" in service
    assert "OnCalendar={{ on_calendar }}" in timer
    assert "Persistent=false" in timer
    assert "OnCalendar={{ notify_on_calendar }}" in notify_timer


def test_runner_has_order_locking_and_weekly_idempotency() -> None:
    runner = (_DEPLOY / "files" / "auto-provision-runner.sh").read_text()

    assert "flock -n 9 || exit 0" in runner
    assert '"$STATE_DIR/last-success-week"' in runner
    assert 'UV_BIN="$PROVISION_HOME/bin/uv"' in runner
    assert ". /etc/auto-provision/env" in runner
    assert "cleanup-script" in runner
    assert '"$UV_BIN" run --locked scripts/run_pyinfra_local.py' in runner
    assert 'sudo -S -p ""' in runner
    assert 'sudo -S -p "" -v' in runner
    assert runner.index('sudo -S -p "" -v') < runner.index('if [ "${CI:-}" != "true" ]; then')
    assert runner.index('sudo -S -p "" -v') < runner.index("cleanup-script")
    assert "update-script" in runner
    assert 'if [ "${CI:-}" != "true" ]; then' in runner
    assert 'export XDG_RUNTIME_DIR="/run/user/$(id -u)"' in runner
    assert runner.index('if [ "${CI:-}" != "true" ]; then') < runner.index("cleanup-script")
    assert runner.index("cleanup-script") < runner.index("run_pyinfra_local.py") < runner.index("update-script")


def test_runner_stop_marks_today_and_notifier_uses_user_bus() -> None:
    runner = (_DEPLOY / "files" / "auto-provision-runner.sh").read_text()
    notifier = (_DEPLOY / "files" / "auto-provision-notify.sh").read_text()

    assert 'printf \'%s\\n\' "$TODAY" > "$STOP_FILE"' in runner
    assert 'if [ ! -S "$RUNTIME_DIR/bus" ]; then' in notifier
    assert 'export XDG_RUNTIME_DIR="$RUNTIME_DIR"' in notifier
    assert 'export DBUS_SESSION_BUS_ADDRESS="unix:path=$RUNTIME_DIR/bus"' in notifier
    assert "sudo systemctl stop auto-provision.service" in notifier
    assert '"$STATE_DIR/stopped-today"' not in notifier
    assert "stopped-today" in notifier
    assert "stopped-today to stop" not in notifier
    assert notifier.rstrip().endswith('> $STATE_DIR/stopped-today" || true')


def test_notifier_exports_the_user_bus_for_notify_send() -> None:
    notifier = (_DEPLOY / "files" / "auto-provision-notify.sh").read_text()

    with TemporaryDirectory() as directory:
        runtime = Path(directory) / "runtime"
        stubs = Path(directory) / "stubs"
        runtime.mkdir()
        stubs.mkdir()
        bus = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        bus.bind(str(runtime / "bus"))
        capture = Path(directory) / "capture"
        notify_send = stubs / "notify-send"
        notify_send.write_text(
            '#!/bin/sh\nprintf \'%s\\n%s\\n\' "$XDG_RUNTIME_DIR" "$DBUS_SESSION_BUS_ADDRESS" > "$CAPTURE"\n'
        )
        notify_send.chmod(0o755)
        script = notifier.replace('RUNTIME_DIR="/run/user/$USER_ID"', f'RUNTIME_DIR="{runtime}"')
        script = script.replace("{{ state_dir }}", directory)
        env = {**os.environ, "PATH": f"{stubs}:{os.environ['PATH']}", "CAPTURE": str(capture)}
        result = subprocess.run(["sh", "-c", script], env=env, check=False)
        bus.close()

        assert result.returncode == 0
        assert capture.read_text().splitlines() == [str(runtime), f"unix:path={runtime}/bus"]


def test_runner_skips_a_stopped_day() -> None:
    runner = (_DEPLOY / "files" / "auto-provision-runner.sh").read_text()

    with TemporaryDirectory() as directory:
        state = Path(directory) / "state"
        checkout = Path(directory) / "checkout" / ".git"
        state.mkdir()
        checkout.mkdir(parents=True)
        (state / "stopped-today").write_text(subprocess.check_output(["date", "+%F"], text=True).strip())
        script = runner.replace("{{ checkout_dir }}", str(checkout.parent)).replace("{{ state_dir }}", str(state))
        script = script.replace("{{ branch }}", "main")
        script_path = Path(directory) / "runner.sh"
        script_path.write_text(script)
        result = subprocess.run(["sh", str(script_path)], env={**os.environ, "HOME": directory}, check=False)
        assert result.returncode == 0


def test_runner_skips_git_sync_in_ci_and_runs_it_outside() -> None:
    runner = (_DEPLOY / "files" / "auto-provision-runner.sh").read_text()

    with TemporaryDirectory() as directory:
        stubs = Path(directory) / "stubs"
        home = Path(directory) / "home"
        stubs.mkdir()
        home.mkdir()
        (home / "bin").mkdir()
        (home / "bin" / "uv").write_text(f"#!/bin/sh\nprintf '%s\\n' \"$*\" >> {directory}/uv.log\nexit 0\n")
        (home / "bin" / "uv").chmod(0o755)
        (stubs / "git").write_text("#!/bin/sh\nexit 42\n")
        (stubs / "sudo").write_text(
            f'#!/bin/sh\nprintf \'%s\\n\' "$*" >> {directory}/sudo.log\ncase "$*" in git*) exit 42;; *) exit 0;; esac\n'
        )
        (stubs / "cleanup-script").write_text("#!/bin/sh\nexit 0\n")
        (stubs / "update-script").write_text("#!/bin/sh\nexit 0\n")
        for stub in (stubs / "git", stubs / "sudo", stubs / "cleanup-script", stubs / "update-script"):
            stub.chmod(0o755)
        script = runner.replace("{{ branch }}", "main").replace(
            'PROVISION_HOME="/home/{{ provision_user }}"', f'PROVISION_HOME="{home}"'
        )
        env = {**os.environ, "HOME": str(home), "PATH": f"{stubs}:{os.environ['PATH']}"}

        ci_state = Path(directory) / "ci-state"
        ci_checkout = Path(directory) / "ci-checkout" / ".git"
        ci_state.mkdir()
        ci_checkout.mkdir(parents=True)
        (ci_state / "stopped-today").write_text("1970-01-01")
        ci_script = script.replace("{{ checkout_dir }}", str(ci_checkout.parent)).replace(
            "{{ state_dir }}", str(ci_state)
        )
        script_path = Path(directory) / "ci-runner.sh"
        script_path.write_text(ci_script)
        result = subprocess.run(["sh", str(script_path)], env={**env, "CI": "true"}, check=False)
        assert result.returncode == 0
        assert (ci_state / "last-success-week").read_text().strip() == subprocess.check_output(
            ["date", "+%G-%V"], text=True
        ).strip()
        assert not (ci_state / "running").exists()
        assert not (ci_state / "stopped-today").exists()
        sudo_log = Path(directory, "sudo.log").read_text()
        assert sudo_log.count("cleanup-script") == 1
        assert sudo_log.count("update-script") == 1
        assert "git" not in sudo_log
        assert "run_pyinfra_local.py" in Path(directory, "uv.log").read_text()

        local_state = Path(directory) / "local-state"
        local_checkout = Path(directory) / "local-checkout" / ".git"
        local_state.mkdir()
        local_checkout.mkdir(parents=True)
        local_script = script.replace("{{ checkout_dir }}", str(local_checkout.parent)).replace(
            "{{ state_dir }}", str(local_state)
        )
        local_script_path = Path(directory) / "local-runner.sh"
        local_script_path.write_text(local_script)
        result = subprocess.run(
            ["sh", str(local_script_path)], env={k: v for k, v in env.items() if k != "CI"}, check=False
        )
        assert result.returncode == 42
        assert not (local_state / "running").exists()


def test_runner_fails_fast_when_sudo_cannot_authenticate() -> None:
    runner = (_DEPLOY / "files" / "auto-provision-runner.sh").read_text()

    with TemporaryDirectory() as directory:
        root = Path(directory)
        stubs = root / "stubs"
        state = root / "state"
        checkout = root / "checkout" / ".git"
        stubs.mkdir()
        state.mkdir()
        checkout.mkdir(parents=True)
        sudo_log = root / "sudo.log"
        (stubs / "sudo").write_text(f'#!/bin/sh\nprintf \'%s\\n\' "$*" >> {sudo_log}\nexit 1\n')
        (stubs / "sudo").chmod(0o755)

        script = (
            runner.replace("{{ checkout_dir }}", str(checkout.parent))
            .replace("{{ state_dir }}", str(state))
            .replace("{{ branch }}", "main")
        )
        script_path = root / "runner.sh"
        script_path.write_text(script)
        result = subprocess.run(
            ["sh", str(script_path)],
            env={
                key: value
                for key, value in {**os.environ, "HOME": directory, "PATH": f"{stubs}:{os.environ['PATH']}"}.items()
                if key != "CI"
            },
            capture_output=True,
            text=True,
            check=False,
        )

        assert result.returncode == 1
        assert "sudo authentication failed" in result.stderr
        assert "-v" in sudo_log.read_text().split()
        assert not (state / "running").exists()


def test_runner_marks_a_signal_during_initial_git_sync_as_stopped_today() -> None:
    runner = (_DEPLOY / "files" / "auto-provision-runner.sh").read_text()

    with TemporaryDirectory() as directory:
        root = Path(directory)
        stubs = root / "stubs"
        home = root / "home"
        state = root / "state"
        checkout = root / "checkout" / ".git"
        stubs.mkdir()
        (home / "bin").mkdir(parents=True)
        state.mkdir()
        checkout.mkdir(parents=True)
        git_log = root / "git.log"
        (stubs / "git").write_text(f"#!/bin/sh\nprintf '%s\\n' \"$*\" > {git_log}\nsleep 10\n")
        (stubs / "sudo").write_text(
            '#!/bin/sh\nfor last_arg; do :; done\nif [ "$last_arg" = "-v" ]; then exit 0; fi\n'
            'while [ "${1#-}" != "$1" ]; do shift; done\nshift\nexec "$@"\n'
        )
        (home / "bin" / "uv").write_text("#!/bin/sh\nexit 0\n")
        for executable in (stubs / "git", stubs / "sudo", home / "bin" / "uv"):
            executable.chmod(0o755)

        script = (
            runner.replace("{{ checkout_dir }}", str(checkout.parent))
            .replace("{{ state_dir }}", str(state))
            .replace("{{ branch }}", "main")
            .replace('PROVISION_HOME="/home/{{ provision_user }}"', f'PROVISION_HOME="{home}"')
        )
        script_path = Path(directory) / "runner.sh"
        script_path.write_text(script)
        process = subprocess.Popen(
            ["sh", str(script_path)],
            env={
                key: value
                for key, value in {**os.environ, "HOME": str(home), "PATH": f"{stubs}:{os.environ['PATH']}"}.items()
                if key != "CI"
            },
            start_new_session=True,
        )
        time.sleep(0.1)
        os.killpg(process.pid, signal.SIGINT)
        result = process.wait()

        assert result == 143
        assert (state / "stopped-today").read_text().strip() == subprocess.check_output(
            ["date", "+%F"], text=True
        ).strip()
        assert not (state / "running").exists()
        assert "-C" in git_log.read_text()

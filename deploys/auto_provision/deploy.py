import io
import os
import shlex

from pyinfra import host
from pyinfra.facts.files import Directory
from pyinfra.operations import apt, files, server, systemd

from operations.filesystem import dirname_of
from operations.user import get_user_name

user = get_user_name()
auto_provision = host.data.auto_provision
service_files = (
    "auto-provision.service",
    "auto-provision.timer",
    "auto-provision-notify.service",
    "auto-provision-notify.timer",
)

if auto_provision["enabled"]:
    home = f"/home/{user}"
    context = {
        **auto_provision,
        "provision_user": user,
        "home": home,
        "state_dir": auto_provision["state_dir"].format(user=user),
        "checkout_dir": auto_provision["checkout_dir"].format(user=user),
    }
    in_ci = auto_provision["ci_environment"] == "true"
    apt.packages(
        name="Install auto-provision notification dependency",
        packages=["libnotify-bin"],
        update=True,
        _sudo=True,
    )
    files.directory(
        name="Create auto-provision state directory",
        path=context["state_dir"],
        user=user,
        group=user,
        mode="755",
    )
    sudo_password = auto_provision["sudo_password"] or os.environ.get("SUDO_PASSWORD") or ""
    if sudo_password:
        files.directory(
            name="Create auto-provision config directory",
            path="/etc/auto-provision",
            mode="755",
            _sudo=True,
        )
        files.put(
            name="Provision auto-provision sudo password file",
            src=io.StringIO(f"SUDO_PASSWORD={shlex.quote(sudo_password)}\n"),
            dest="/etc/auto-provision/env",
            mode="600",
            _sudo=True,
        )
    if not in_ci:
        server.shell(
            name="Clone auto-provision checkout",
            commands=f"git clone {auto_provision['repo_url']} {context['checkout_dir']}",
            _if=lambda: host.get_fact(Directory, context["checkout_dir"]) is None,
            _sudo=True,
        )
        server.shell(
            name="Restrict auto-provision checkout to root",
            commands=f"chown -R root:root {context['checkout_dir']}",
            _sudo=True,
        )
    for filename in ("auto-provision-runner.sh", "auto-provision-notify.sh"):
        files.template(
            name=f"Install {filename}",
            src=f"{dirname_of(__file__)}/files/{filename}",
            dest=f"/usr/local/bin/{filename[:-3]}",
            **context,
            _sudo=True,
            mode="755",
        )
    files.template(
        name="Install auto-provision sudoers rule",
        src=f"{dirname_of(__file__)}/files/auto-provision.sudoers",
        dest="/etc/sudoers.d/auto-provision",
        **context,
        _sudo=True,
        mode="0440",
    )
    server.shell(
        name="Validate auto-provision sudoers rule",
        commands=["visudo -cf /etc/sudoers.d/auto-provision"],
        _sudo=True,
    )
    for filename in service_files:
        files.template(
            name=f"Install {filename}",
            src=f"{dirname_of(__file__)}/files/{filename}",
            dest=f"/etc/systemd/system/{filename}",
            **context,
            _sudo=True,
            mode="644",
        )
    systemd.service(
        name="Enable auto-provision timers",
        service="auto-provision.timer",
        enabled=True,
        daemon_reload=True,
        _sudo=True,
    )
    systemd.service(
        name="Enable auto-provision notification timer",
        service="auto-provision-notify.timer",
        enabled=True,
        _sudo=True,
    )
else:
    for filename in service_files:
        systemd.service(
            name=f"Disable {filename}",
            service=filename,
            enabled=False,
            running=False,
            daemon_reload=filename == service_files[0],
            _sudo=True,
        )
        files.file(
            name=f"Remove {filename}",
            path=f"/etc/systemd/system/{filename}",
            present=False,
            _sudo=True,
        )
    files.file(
        name="Remove auto-provision sudoers rule",
        path="/etc/sudoers.d/auto-provision",
        present=False,
        _sudo=True,
    )
    files.file(
        name="Remove auto-provision sudo password file",
        path="/etc/auto-provision/env",
        present=False,
        _sudo=True,
    )

import os

from pyinfra import host, local
from pyinfra.facts.files import Directory
from pyinfra.facts.server import Command
from pyinfra.operations import files, server, systemd

from operations.filesystem import DEPLOYS_DIR
from operations.user import get_user_name

if host.data.ai_agent_devcontainer["enabled"]:
    user_name = get_user_name()

    deploy_dir = str(os.path.dirname(__file__))
    files_dir = os.path.join(deploy_dir, "files")

    local.include(f"{DEPLOYS_DIR}/development_tools/devcontainer_cli/deploy.py")

    systemd_user_manager_available = (
        host.get_fact(
            Command,
            "systemctl --user show --no-pager >/dev/null 2>&1 && printf available || true",
        )
        or ""
    ).strip() == "available"

    server.shell(
        name="Create ai-agent-devcontainer-home docker volume",
        commands=["docker volume create ai-agent-devcontainer-home"],
        _sudo=True,
        _if=lambda: host.get_fact(Directory, "/var/lib/docker/volumes/ai-agent-devcontainer-home") is None,
    )

    files.directory(
        name="Ensure ai-agent-devcontainer config directory exists",
        path=f"/home/{user_name}/.config/ai-agent-devcontainer",
        user=user_name,
        group=user_name,
        mode="755",
    )

    files.directory(
        name="Ensure user bin directory exists",
        path=f"/home/{user_name}/bin",
        user=user_name,
        group=user_name,
        mode="775",
    )

    files.put(
        name="Copy devcontainer script",
        src=os.path.join(files_dir, "start-ai-agent-devcontainer.sh"),
        dest=f"/home/{user_name}/bin/start-ai-agent-devcontainer",
        user=user_name,
        group=user_name,
        mode="775",
    )

    files.put(
        name="Copy devcontainer shell script",
        src=os.path.join(files_dir, "shell-ai-agent-devcontainer.sh"),
        dest=f"/home/{user_name}/bin/shell-ai-agent-devcontainer",
        user=user_name,
        group=user_name,
        mode="775",
    )

    files.put(
        name="Copy devcontainer check script",
        src=os.path.join(files_dir, "check-ai-agent-devcontainer.sh"),
        dest=f"/home/{user_name}/bin/check-ai-agent-devcontainer",
        user=user_name,
        group=user_name,
        mode="775",
    )

    if systemd_user_manager_available:
        files.directory(
            name="Ensure systemd user config directory exists",
            path=f"/home/{user_name}/.config/systemd/user",
            user=user_name,
            group=user_name,
            mode="755",
        )

        files.put(
            name="Copy check-ai-agent-devcontainer service",
            src=os.path.join(files_dir, "check-ai-agent-devcontainer.service"),
            dest=f"/home/{user_name}/.config/systemd/user/check-ai-agent-devcontainer.service",
            user=user_name,
            group=user_name,
            mode="644",
        )

        files.put(
            name="Copy check-ai-agent-devcontainer timer",
            src=os.path.join(files_dir, "check-ai-agent-devcontainer.timer"),
            dest=f"/home/{user_name}/.config/systemd/user/check-ai-agent-devcontainer.timer",
            user=user_name,
            group=user_name,
            mode="644",
        )

        systemd.service(
            name="Enable and start check-ai-agent-devcontainer timer",
            service="check-ai-agent-devcontainer.timer",
            user_mode=True,
            daemon_reload=True,
            enabled=True,
            running=True,
        )

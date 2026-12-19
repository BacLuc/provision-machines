from pyinfra import host
from pyinfra.operations import apt, systemd

if host.data.rdp["enabled"]:
    apt.packages(
        name="Install RDP packages",
        packages=["xrdp", "xorgxrdp"],
        update=True,
        _sudo=True,
    )

    systemd.service(
        name="Enable and start xrdp service",
        service="xrdp",
        enabled=True,
        running=True,
        _sudo=True,
    )

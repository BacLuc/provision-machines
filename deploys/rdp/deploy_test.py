import runpy
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any, cast

import pytest

DEPLOY = Path(__file__).parent / "deploy.py"


def test_enabled_rdp_installs_packages_and_starts_service(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[str, dict[str, object]]] = []
    pyinfra = cast(Any, ModuleType("pyinfra"))
    pyinfra.host = SimpleNamespace(data=SimpleNamespace(rdp={"enabled": True}))
    operations = cast(Any, ModuleType("pyinfra.operations"))
    apt = cast(Any, ModuleType("pyinfra.operations.apt"))
    systemd = cast(Any, ModuleType("pyinfra.operations.systemd"))
    apt.packages = lambda **kwargs: calls.append(("packages", kwargs))
    systemd.service = lambda **kwargs: calls.append(("service", kwargs))
    operations.apt = apt
    operations.systemd = systemd
    pyinfra.operations = operations
    monkeypatch.setitem(sys.modules, "pyinfra", pyinfra)
    monkeypatch.setitem(sys.modules, "pyinfra.operations", operations)
    monkeypatch.setitem(sys.modules, "pyinfra.operations.apt", apt)
    monkeypatch.setitem(sys.modules, "pyinfra.operations.systemd", systemd)

    runpy.run_path(str(DEPLOY))

    assert calls == [
        (
            "packages",
            {
                "name": "Install RDP packages",
                "packages": ["xrdp", "xorgxrdp"],
                "update": True,
                "_sudo": True,
            },
        ),
        (
            "service",
            {
                "name": "Enable and start xrdp service",
                "service": "xrdp",
                "enabled": True,
                "running": True,
                "_sudo": True,
            },
        ),
    ]


def test_disabled_rdp_does_not_run_operations(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[str, dict[str, object]]] = []
    pyinfra = cast(Any, ModuleType("pyinfra"))
    pyinfra.host = SimpleNamespace(data=SimpleNamespace(rdp={"enabled": False}))
    operations = cast(Any, ModuleType("pyinfra.operations"))
    apt = cast(Any, ModuleType("pyinfra.operations.apt"))
    systemd = cast(Any, ModuleType("pyinfra.operations.systemd"))
    apt.packages = lambda **kwargs: calls.append(("packages", kwargs))
    systemd.service = lambda **kwargs: calls.append(("service", kwargs))
    operations.apt = apt
    operations.systemd = systemd
    pyinfra.operations = operations
    monkeypatch.setitem(sys.modules, "pyinfra", pyinfra)
    monkeypatch.setitem(sys.modules, "pyinfra.operations", operations)
    monkeypatch.setitem(sys.modules, "pyinfra.operations.apt", apt)
    monkeypatch.setitem(sys.modules, "pyinfra.operations.systemd", systemd)

    runpy.run_path(str(DEPLOY))

    assert calls == []

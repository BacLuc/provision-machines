import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

import pytest

_REGISTRY = Path(__file__).parents[1] / "deploys/firefox_gmail/registry.py"
_SPEC = importlib.util.spec_from_file_location("firefox_gmail_registry", _REGISTRY)
assert _SPEC is not None
assert _SPEC.loader is not None
_MODULE = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_MODULE)
read_registry_tabs = _MODULE.read_registry_tabs


def _load_deploy(
    monkeypatch: pytest.MonkeyPatch,
    *,
    enabled: bool,
    registry: str | None = None,
) -> list[dict[str, Any]]:
    monkeypatch.syspath_prepend(str(Path(__file__).parents[1]))
    operations: list[dict[str, Any]] = []

    class Files:
        def directory(self, **kwargs: Any) -> None:
            operations.append({"operation": "directory", **kwargs})

        def file(self, **kwargs: Any) -> SimpleNamespace:
            operations.append({"operation": "file", **kwargs})
            return SimpleNamespace(changed=False)

        def put(self, **kwargs: Any) -> SimpleNamespace:
            operation = {"operation": "put", **kwargs}
            operations.append(operation)
            return SimpleNamespace(changed=False)

    class Server:
        def shell(self, **kwargs: Any) -> None:
            operations.append({"operation": "shell", **kwargs})

    class File:
        pass

    class FileContents:
        pass

    def get_fact(fact: object, path: str) -> bool | list[str] | None:
        if fact is FileContents:
            return [registry] if registry is not None else None
        return False

    host = SimpleNamespace(
        data=SimpleNamespace(firefox_gmail={"enabled": enabled}),
        get_fact=get_fact,
    )
    pyinfra = ModuleType("pyinfra")
    vars(pyinfra)["host"] = host
    facts = ModuleType("pyinfra.facts")
    facts_files = ModuleType("pyinfra.facts.files")
    vars(facts_files)["File"] = File
    vars(facts_files)["FileContents"] = FileContents
    operations_module = ModuleType("pyinfra.operations")
    vars(operations_module)["files"] = Files()
    vars(operations_module)["server"] = Server()
    user_operations = ModuleType("operations.user")
    vars(user_operations)["get_user_name"] = lambda: "runner"
    filesystem_operations = ModuleType("operations.filesystem")
    vars(filesystem_operations)["dirname_of"] = lambda path: str(Path(path).parent)
    monkeypatch.setitem(sys.modules, "pyinfra", pyinfra)
    monkeypatch.setitem(sys.modules, "pyinfra.facts", facts)
    monkeypatch.setitem(sys.modules, "pyinfra.facts.files", facts_files)
    monkeypatch.setitem(sys.modules, "pyinfra.operations", operations_module)
    monkeypatch.setitem(sys.modules, "operations.user", user_operations)
    monkeypatch.setitem(sys.modules, "operations.filesystem", filesystem_operations)

    spec = importlib.util.spec_from_file_location(
        "firefox_gmail_deploy",
        Path(__file__).parents[1] / "deploys/firefox_gmail/deploy.py",
    )
    assert spec is not None
    assert spec.loader is not None
    spec.loader.exec_module(importlib.util.module_from_spec(spec))
    return operations


def test_read_registry_tabs_rejects_unrecognized_structure() -> None:
    with pytest.raises(ValueError):
        read_registry_tabs(['{"version": 1}'])


def test_read_registry_tabs_rejects_invalid_json() -> None:
    with pytest.raises(ValueError):
        read_registry_tabs(["not json"])


def test_read_registry_tabs_preserves_existing_tabs() -> None:
    tabs = [{"id": "other", "name": "Other"}]

    assert read_registry_tabs([json.dumps({"version": 1, "taskbarTabs": tabs})]) == tabs


def test_enabled_deploy_captures_launcher_icons_and_registry_convergence(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    existing = [{"id": "other", "name": "Other"}, {"id": "7e027122-6060-40ef-bfca-68f8b1c835af", "name": "Old"}]
    operations = _load_deploy(
        monkeypatch,
        enabled=True,
        registry=json.dumps({"version": 1, "taskbarTabs": existing}),
    )

    puts = [operation for operation in operations if operation["operation"] == "put"]
    destinations = {operation["dest"] for operation in puts}
    assert destinations == {
        "/home/runner/.local/share/applications/firefox_firefox.gmail.desktop",
        "/home/runner/.local/share/icons/hicolor/256x256/apps/firefox-gmail.png",
        "/home/runner/.local/share/icons/hicolor/512x512/apps/firefox-gmail.png",
        "/home/runner/.local/share/pixmaps/firefox-gmail.png",
        "/home/runner/snap/firefox/common/.mozilla/firefox/gmail.pwa/user.js",
        "/home/runner/snap/firefox/common/.mozilla/firefox/gmail.pwa/taskbartabs/taskbartabs.json",
    }

    launcher = next(operation for operation in puts if operation["dest"].endswith("firefox_firefox.gmail.desktop"))
    launcher_content = launcher["src"].getvalue()
    assert "Exec=firefox --name=firefox_firefox.gmail --no-remote" in launcher_content
    assert "-taskbar-tab 7e027122-6060-40ef-bfca-68f8b1c835af -new-window" in launcher_content
    assert 'https://mail.google.com"' in launcher_content
    assert "Icon=firefox-gmail" in launcher_content
    assert "StartupWMClass=firefox_firefox.gmail" in launcher_content
    assert (
        'user_pref("browser.taskbarTabs.enabled", true);'
        in next(operation for operation in puts if operation["dest"].endswith("/user.js"))["src"].getvalue()
    )

    registry = next(operation for operation in puts if operation["dest"].endswith("/taskbartabs/taskbartabs.json"))
    registry_content = json.loads(registry["src"].getvalue())
    assert registry_content["version"] == 1
    assert registry_content["taskbarTabs"][0] == existing[0]
    assert registry_content["taskbarTabs"][1] == {
        "id": "7e027122-6060-40ef-bfca-68f8b1c835af",
        "scopes": [{"hostname": "mail.google.com"}],
        "userContextId": 0,
        "startUrl": "https://mail.google.com",
        "name": "Gmail",
        "shortcutRelativePath": "firefox_firefox.gmail.desktop",
    }

    icon_sources = {operation["dest"]: operation["src"] for operation in puts if operation["dest"].endswith(".png")}
    assert icon_sources["/home/runner/.local/share/icons/hicolor/256x256/apps/firefox-gmail.png"].endswith(
        "/files/icons/gmail-256.png"
    )
    assert icon_sources["/home/runner/.local/share/icons/hicolor/512x512/apps/firefox-gmail.png"].endswith(
        "/files/icons/gmail-512.png"
    )
    assert icon_sources["/home/runner/.local/share/pixmaps/firefox-gmail.png"].endswith("/files/icons/gmail-256.png")
    for source in icon_sources.values():
        assert Path(source).is_file()
        assert Path(source).read_bytes().startswith(b"\x89PNG\r\n\x1a\n")


def test_disabled_deploy_schedules_no_operations(monkeypatch: pytest.MonkeyPatch) -> None:
    assert _load_deploy(monkeypatch, enabled=False) == []


@pytest.mark.parametrize("registry", ["not json", '{"version": 1}'])
def test_deploy_does_not_write_unrecognized_registry(monkeypatch: pytest.MonkeyPatch, registry: str) -> None:
    registry_writes: list[str] = []
    monkeypatch.syspath_prepend(str(Path(__file__).parents[1]))

    class Files:
        def directory(self, **kwargs: object) -> None:
            return None

        def file(self, **kwargs: object) -> SimpleNamespace:
            return SimpleNamespace(changed=False)

        def put(self, **kwargs: object) -> SimpleNamespace:
            registry_writes.append(str(kwargs["dest"]))
            return SimpleNamespace(changed=False)

    class Server:
        def shell(self, **kwargs: object) -> None:
            return None

    host = SimpleNamespace(
        data=SimpleNamespace(firefox_gmail={"enabled": True}),
        get_fact=lambda fact, path: [registry] if fact is not None else None,
    )
    pyinfra = ModuleType("pyinfra")
    vars(pyinfra)["host"] = host
    facts = ModuleType("pyinfra.facts")
    facts_files = ModuleType("pyinfra.facts.files")
    vars(facts_files)["File"] = object
    vars(facts_files)["FileContents"] = object
    operations = ModuleType("pyinfra.operations")
    vars(operations)["files"] = Files()
    vars(operations)["server"] = Server()
    user_operations = ModuleType("operations.user")
    vars(user_operations)["get_user_name"] = lambda: "runner"
    monkeypatch.setitem(sys.modules, "pyinfra", pyinfra)
    monkeypatch.setitem(sys.modules, "pyinfra.facts", facts)
    monkeypatch.setitem(sys.modules, "pyinfra.facts.files", facts_files)
    monkeypatch.setitem(sys.modules, "pyinfra.operations", operations)
    monkeypatch.setitem(sys.modules, "operations.user", user_operations)

    spec = importlib.util.spec_from_file_location(
        "firefox_gmail_deploy", Path(__file__).parents[1] / "deploys/firefox_gmail/deploy.py"
    )
    assert spec is not None
    assert spec.loader is not None
    with pytest.raises(ValueError):
        spec.loader.exec_module(importlib.util.module_from_spec(spec))

    assert not any(path.endswith("/taskbartabs/taskbartabs.json") for path in registry_writes)

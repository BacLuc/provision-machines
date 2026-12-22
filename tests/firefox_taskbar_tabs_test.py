import importlib.util
import os

_GROUP_DATA = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "group_data",
    "all.py",
)
_ICONS = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "deploys",
    "firefox_taskbar_tabs",
    "files",
    "icons",
)
_spec = importlib.util.spec_from_file_location("group_data_all", _GROUP_DATA)
assert _spec is not None
assert _spec.loader is not None
mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(mod)


def test_every_tab_and_instance_has_a_committed_icon() -> None:
    keys = [*mod.firefox_taskbar_tabs["tabs"], *mod.firefox_taskbar_tabs.get("instances", {})]
    assert keys
    for key in keys:
        assert os.path.isfile(os.path.join(_ICONS, f"{key}-256.png")), key

import importlib.util
import json
import sys
import tempfile
from pathlib import Path

spec = importlib.util.spec_from_file_location("actions", sys.argv[1])
a = importlib.util.module_from_spec(spec)
spec.loader.exec_module(a)
action = {"id": "lock", "label": "Lock screen", "argv": ["screen-lock"], "confirm": False}
with tempfile.TemporaryDirectory() as directory:
    path = Path(directory) / "actions.json"
    path.write_text(json.dumps({"common": [action], "private": []}))
    assert a.load_actions(path)["common"] == [action]
    for invalid in [
        {"common": [action], "private": [action]},
        {"common": [action | {"argv": "systemctl reboot"}], "private": []},
        {"common": [action | {"argv": []}], "private": []},
        {"common": [action | {"confirm": "yes"}], "private": []},
        {"common": [action | {"auth": "polkit"}], "private": []},
        {"common": [action | {"confirm_message": 7}], "private": []},
        {"common": [action | {"requires_nonempty_file": "relative/state"}], "private": []},
        {"common": [action | {"requires_nonempty_file": "/tmp/a\0b"}], "private": []},
    ]:
        path.write_text(json.dumps(invalid))
        try:
            a.load_actions(path)
        except ValueError:
            pass
        else:
            raise AssertionError("invalid control-center spec accepted")
    valid = {
        "id": "wallpaper-delete",
        "label": "Delete Wallpaper",
        "argv": ["wallpaper-ctl", "delete"],
        "confirm": True,
        "auth": "sudo",
        "confirm_message": "Permanently delete this source file?",
        "requires_nonempty_file": "/var/lib/keke-plymouth/current-source",
    }
    path.write_text(json.dumps({"common": [valid], "private": []}))
    assert a.load_actions(path)["common"] == [valid]
    choices = {"id": "wallpaper-choices", "label": "Choices Mode…",
               "argv": ["wallpaper-ctl", "choices"], "pick_image": True,
               "auth": "sudo", "confirm": False}
    path.write_text(json.dumps({"common": [choices], "private": []}))
    assert a.load_actions(path)["common"] == [choices]
    assert a.action_tab("common", choices) == "wallpaper"
    assert a.action_tab("common", action) == "system"
    assert a.action_tab("private", {"id": "steam"}) == "system"
    assert a.action_tab("private", choices) == "system"
    for mode in ("default", "choices", "", "invalid"):
        assert not a.action_available(valid, lambda _: True, mode)
    for mode in ("random", "sfw"):
        assert a.action_available(valid, lambda _: True, mode)
        assert not a.action_available(valid, lambda _: False, mode)
    assert a.action_available(choices, lambda _: False, "choices")
events = []
a.execute_action(action, lambda: events.append("closed"), lambda *argv: events.append(argv))
assert events == ["closed", ("screen-lock",)]
print("control-center argv/schema/close-before-action: PASS")

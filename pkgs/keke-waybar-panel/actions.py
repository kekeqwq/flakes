"""Declarative control-center spec: argv only, no host checks or shell eval."""
import json


def load_actions(path):
    with open(path) as handle:
        spec = json.load(handle)
    seen = set()
    for section in ("common", "private"):
        if not isinstance(spec.get(section), list):
            raise ValueError("Expected common/private action lists")
        for action in spec[section]:
            if not isinstance(action.get("id"), str) or action["id"] in seen:
                raise ValueError("Action IDs must be unique")
            seen.add(action["id"])
            if not isinstance(action.get("label"), str) or not action["label"]:
                raise ValueError("Action label required")
            argv = action.get("argv")
            if not isinstance(argv, list) or not argv or not all(isinstance(v, str) and v and "\0" not in v for v in argv):
                raise ValueError("Expected nonempty argv vector")
            if not isinstance(action.get("confirm"), bool):
                raise ValueError("Explicit confirmation policy required")
            if action.get("auth") not in (None, "sudo"):
                raise ValueError("Unsupported action authentication")
            if type(action.get("pick_image", False)) is not bool:
                raise ValueError("Expected boolean image chooser policy")
            if action.get("pick_image") and (
                section != "common" or action["id"] != "wallpaper-choices"
                or action.get("auth") != "sudo" or action["confirm"]
            ):
                raise ValueError("The file chooser is for Choices Mode only")
            if action.get("confirm_message") is not None and not isinstance(action["confirm_message"], str):
                raise ValueError("Expected confirmation message text")
            state = action.get("requires_nonempty_file")
            if state is not None and not (isinstance(state, str) and state.startswith("/") and "\0" not in state):
                raise ValueError("Expected absolute state file path")
    return spec


def action_tab(section, action):
    return "wallpaper" if section == "common" and action["id"].startswith("wallpaper-") else "system"


def action_available(action, state_ready, wallpaper_mode):
    path = action.get("requires_nonempty_file")
    return (not path or state_ready(path)) and (
        action["id"] != "wallpaper-delete" or wallpaper_mode in ("random", "sfw")
    )


def execute_action(action, close, launch):
    # Hide the overlay before changing session, locking or asking logind to act.
    close()
    launch(*action["argv"])

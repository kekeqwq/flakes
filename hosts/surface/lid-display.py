"""Surface-only Niri lid actions. No daemon, sleep request or lock manipulation."""

import fcntl
import json
import os
import subprocess
import sys
from pathlib import Path


def run(*args):
    return subprocess.run(
        args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        text=True, check=True, timeout=3,
    ).stdout.strip()


def panel_only(niri, drm):
    # Niri 26.04 DPMS operates on ALL monitors. Reject even an inactive
    # external connector, a stale IPC inventory, or an incomplete DRM view.
    outputs = json.loads(run(niri, "msg", "--json", "outputs"))
    if not isinstance(outputs, dict) or set(outputs) != {"eDP-1"}:
        return False
    panel = outputs["eDP-1"]
    if (not isinstance(panel, dict) or panel.get("name") != "eDP-1"
            or type(panel.get("current_mode")) is not int or panel["current_mode"] < 0
            or not isinstance(panel.get("logical"), dict)):
        return False
    panels = list(drm.glob("card*-eDP-1"))
    if len(panels) != 1:
        return False
    card = panels[0].name.removesuffix("-eDP-1")
    # status is the cached DRM connector status, not a detect request.
    return all((drm / f"{card}-{name}" / "status").read_text().strip() == expected
               for name, expected in (("eDP-1", "connected"), ("DP-1", "disconnected"), ("DP-2", "disconnected")))


def closed(busctl):
    return run(busctl, "get-property", "org.freedesktop.login1", "/org/freedesktop/login1",
               "org.freedesktop.login1.Manager", "LidClosed") == "b true"


def handle(niri, busctl, edge, state, drm):
    # Serialize independent spawn processes. The marker belongs to this Niri
    # socket only; never power on a dock just because the lid was opened.
    marker = state / "restore"
    lock_fd = os.open(state, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(lock_fd, fcntl.LOCK_EX)
        if edge == "close":
            if not panel_only(niri, drm) or not closed(busctl):
                return
            # Set before IPC: an interrupted request may have reached Niri.
            marker.mkdir(mode=0o700, exist_ok=True)
            keep_off = False
            try:
                run(niri, "msg", "action", "power-off-monitors")
                # Undo on a racing open/hotplug or an uncertain response.
                keep_off = closed(busctl) and panel_only(niri, drm)
            finally:
                if not keep_off:
                    run(niri, "msg", "action", "power-on-monitors")
                    marker.rmdir()
        elif edge == "open" and marker.is_dir():
            run(niri, "msg", "action", "power-on-monitors")
            marker.rmdir()
    finally:
        os.close(lock_fd)


def main(niri, busctl, edge):
    sock = Path(os.environ["NIRI_SOCKET"])
    if (not sock.is_absolute() or sock.parent != Path(os.environ["XDG_RUNTIME_DIR"])
            or sock.is_symlink() or not sock.is_socket() or sock.parent.stat().st_uid != os.getuid()
            or sock.stat().st_uid != os.getuid()):
        raise ValueError("unexpected Niri session")
    state = sock.with_name("surface-lid-" + sock.name)
    state.mkdir(mode=0o700, exist_ok=True)
    handle(niri, busctl, edge, state, Path("/sys/class/drm"))


if __name__ == "__main__":
    try:
        main(*sys.argv[1:])
    except (OSError, ValueError, KeyError, subprocess.SubprocessError):
        sys.exit("Surface lid: could not confirm display state")

"""Resolve the local Rex app's focused block without reading terminal contents."""
import json
import re
import subprocess
import sys


REX = "/Applications/Rex.app/Contents/Helpers/Rex Server.rex/Contents/MacOS/rex"
BLOCK = re.compile(r"block:[0-9a-f-]+", re.ASCII)
SESSION = re.compile(r"session:[0-9a-f-]+", re.ASCII)


def query(*args):
    return json.loads(subprocess.check_output(
        [REX, *args, "--json"], stderr=subprocess.DEVNULL, timeout=0.6,
    ))


def focused_block(pid, query=query):
    sessions = {
        session
        for client in query("client", "ls")["clients"]
        if client.get("info", {}).get("kind") == "app"
        and client.get("principal", {}).get("pid") == pid
        and client.get("connection_state") == "connected"
        for session in client.get("session_ids", [])
        if SESSION.fullmatch(session)
    }
    # The public client listing has no selected-session field. Never guess.
    if len(sessions) != 1:
        return None
    session = query("session", "inspect", next(iter(sessions)))
    for window in session["windows"]:
        if window["window_id"] == session.get("active_window_id"):
            block = window.get("focused_block_id")
            return block if isinstance(block, str) and BLOCK.fullmatch(block) else None
    return None


if __name__ == "__main__":
    try:
        block = focused_block(int(sys.argv[1]))
        if block:
            print(block)
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
        sys.exit(1)

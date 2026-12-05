"""Read focus and Pi's metadata from Rex, never terminal input or output."""
from datetime import datetime, timezone
import json
import re
import subprocess
import sys


REX = "/Applications/Rex.app/Contents/Helpers/Rex Server.rex/Contents/MacOS/rex"
BLOCK = re.compile(r"block:[0-9a-f-]+", re.ASCII)
SESSION = re.compile(r"session:[0-9a-f-]+", re.ASCII)
SHELLS = {"fish", "zsh", "bash", "sh", "dash", "ksh", "tcsh", "csh", "nu"}
SELECTED = """
const rex = Application('com.superlogical.rex');
if (!rex.running()) throw Error('Rex is not running');
const session = rex.currentSession;
JSON.stringify([session.id(), session.remote() ? session.hostName() : null]);
"""


def query(host, *args):
    server = [f"--server={host}"] if host is not None else []
    # Block RPC replies are already JSON and don't accept a --json flag.
    flags = [] if args[:2] == ("block", "call") else ["--json"]
    return json.loads(subprocess.check_output(
        [REX, *server, *args, *flags], stderr=subprocess.DEVNULL, timeout=1,
    ))


def selected_session():
    return json.loads(subprocess.check_output(
        ["/usr/bin/osascript", "-l", "JavaScript", "-e", SELECTED],
        stderr=subprocess.DEVNULL, timeout=1,
    ))


def editing_record(records, now):
    for record in records:
        if (record.get("id"), record.get("app"), record.get("state")) != (
            "pi-ime", "pi", "idle",
        ):
            continue
        try:
            updated = datetime.fromisoformat(record["updated_at"]).timestamp()
        except (ValueError, KeyError, TypeError):
            continue
        if -2 <= now - updated < 7:
            return True
    return False


def focus(query=query, selected=selected_session, now=None):
    identity, host = selected()
    _, separator, session_id = identity.partition("/")
    if not separator or not SESSION.fullmatch(session_id):
        return None
    if host is not None and (not isinstance(host, str) or not host or ":" in host):
        return None
    session = query(host, "session", "inspect", session_id)
    for window in session["windows"]:
        if window["window_id"] != session.get("active_window_id"):
            continue
        block = window.get("focused_block_id")
        if not isinstance(block, str) or not BLOCK.fullmatch(block):
            return None
        if host is None:
            # A shell in the foreground is stronger evidence than a stale Pi
            # lease. Do not confuse Rex's terminal child (often the shell)
            # with the foreground process actually receiving the input.
            try:
                process = query(None, "block", "call", "-b", block, "process")
                foreground = process.get("foreground") or {}
                if foreground.get("pid", 0) > 0 and foreground.get("name") in SHELLS:
                    return f"{block} shell"
            except (OSError, ValueError, TypeError, AttributeError, subprocess.SubprocessError):
                pass
            return f"{block} local"
        records = query(host, "block", "call", "-b", block, "program_status")["records"]
        current = now if now is not None else datetime.now(timezone.utc).timestamp()
        return f"{block} {'editing' if editing_record(records, current) else 'abc'}"
    return None


if __name__ == "__main__":
    try:
        result = focus()
        if result:
            print(result)
    except (OSError, ValueError, KeyError, TypeError, AttributeError, subprocess.SubprocessError):
        sys.exit(1)

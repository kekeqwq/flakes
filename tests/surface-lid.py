"""Simulate Type Cover edges. Never contact the running compositor or logind."""

import json
import os
import runpy
import socket
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

api = runpy.run_path(sys.argv.pop(1))
handle = api["handle"]
PANEL = {"name": "eDP-1", "current_mode": 0, "logical": {"scale": 2}}
OFF, ON = "power-off-monitors", "power-on-monitors"


class Lid(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.state = self.root / "session"
        self.state.mkdir()
        self.marker = self.state / "restore"
        self.drm = self.root / "drm"
        for name in ("eDP-1", "DP-1", "DP-2"):
            path = self.drm / ("card7-" + name)
            path.mkdir(parents=True)
            (path / "status").write_text("connected\n" if name == "eDP-1" else "disconnected\n")
        self.actions = []
        self.outputs = {"eDP-1": PANEL}
        self.closed = "b true"
        self.on_action = lambda action: None
        self.enterContext(patch.dict(handle.__globals__, run=self.fake))

    def fake(self, *args):
        if args == ("niri", "msg", "--json", "outputs"):
            return json.dumps(self.outputs)
        if args == ("busctl", "get-property", "org.freedesktop.login1", "/org/freedesktop/login1",
                    "org.freedesktop.login1.Manager", "LidClosed"):
            return self.closed
        self.assertIn(args, [("niri", "msg", "action", a) for a in (OFF, ON)])
        self.assertTrue(self.marker.is_dir())
        self.actions.append(args[-1])
        self.on_action(args[-1])
        return ""

    def send(self, edge):
        handle("niri", "busctl", edge, self.state, self.drm)

    def test_single_panel_close_then_open(self):
        self.send("open")
        self.send("close")
        self.assertEqual(self.actions, [OFF])
        self.assertTrue(self.marker.is_dir())
        self.closed = "b false"
        self.send("open")
        self.send("open")
        self.send("close")  # late spawn after reopening
        self.assertEqual(self.actions, [OFF, ON])
        self.assertFalse(self.marker.exists())

    def test_never_blank_a_dock_or_other_output(self):
        for key in ("DP-1", "DP-2", "HDMI-A-1", "unknown"):
            for mode in (0, None):
                self.outputs = {"eDP-1": PANEL, key: {"current_mode": mode}}
                self.send("close")
                self.send("open")
        self.assertEqual(self.actions, [])

    def test_incomplete_or_unknown_is_not_single(self):
        for data in ({}, [], {"DP-2": PANEL}, {"eDP-1": None}, {"eDP-1": {}},
                     *({"eDP-1": dict(PANEL, **fields)} for fields in (
                         {"name": "DP-1"}, {"current_mode": None}, {"current_mode": False},
                         {"current_mode": -1}, {"logical": None}))):
            self.outputs = data
            self.send("close")
        self.outputs = {"eDP-1": PANEL}
        for status in ("b false", "true", "", "b true extra"):
            self.closed = status
            self.send("close")
        self.assertEqual(self.actions, [])

    def test_cached_drm_view_must_agree(self):
        for name in ("DP-1", "DP-2", "eDP-1"):
            status = self.drm / ("card7-" + name) / "status"
            original = status.read_text()
            for value in ("unknown", "disconnected" if name == "eDP-1" else "connected"):
                status.write_text(value)
                self.send("close")
            status.unlink()
            with self.assertRaises(FileNotFoundError):
                self.send("close")
            status.write_text(original)
        (self.drm / "card2-eDP-1").mkdir()
        self.send("close")
        self.assertEqual(self.actions, [])

    def test_open_or_hotplug_during_ipc_undoes_global_off(self):
        for change in (lambda: setattr(self, "closed", "b false"),
                       lambda: self.outputs.update({"DP-2": {"current_mode": 0}}),
                       lambda: (self.drm / "card7-DP-2/status").write_text("connected")):
            self.outputs = {"eDP-1": PANEL}
            self.closed = "b true"
            self.actions.clear()
            self.on_action = lambda action, change=change: change() if action == OFF else None
            self.send("close")
            self.assertEqual(self.actions, [OFF, ON])
            self.assertFalse(self.marker.exists())

    def test_uncertain_off_and_failed_restore(self):
        def fail(action):
            raise subprocess.TimeoutExpired(action, 3)

        self.on_action = fail
        with self.assertRaises(subprocess.TimeoutExpired):
            self.send("close")
        self.assertEqual(self.actions, [OFF, ON])
        self.assertTrue(self.marker.is_dir())
        self.on_action = lambda action: None
        self.send("open")
        self.assertEqual(self.actions, [OFF, ON, ON])
        self.assertFalse(self.marker.exists())

    def test_no_other_session_inherits_restore(self):
        self.send("close")
        other = self.root / "other"
        other.mkdir()
        handle("niri", "busctl", "open", other, self.drm)
        self.assertEqual(self.actions, [OFF])
        self.assertTrue(self.marker.is_dir())
        self.outputs = {"DP-2": {"current_mode": 0}}
        self.send("open")  # still restore our global action after a topology change
        self.assertEqual(self.actions, [OFF, ON])

    def test_socket_must_belong_to_runtime_directory(self):
        path = self.root / "niri.sock"
        with socket.socket(socket.AF_UNIX) as sock, patch.dict(os.environ, NIRI_SOCKET=str(path)):
            sock.bind(str(path))
            with patch.dict(os.environ, XDG_RUNTIME_DIR=str(self.state)), self.assertRaises(ValueError):
                api["main"]("niri", "busctl", "open")
            with patch.dict(os.environ, XDG_RUNTIME_DIR=str(self.root)):
                api["main"]("niri", "busctl", "open")
                self.assertTrue((self.root / "surface-lid-niri.sock").is_dir())
        self.assertFalse(self.actions)


if __name__ == "__main__":
    unittest.main()

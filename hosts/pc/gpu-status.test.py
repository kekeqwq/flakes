"""Offline fixtures only. Never query the machine running the build."""

import os
import runpy
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

status = runpy.run_path(sys.argv.pop())


class Inventory(unittest.TestCase):
    def test_handoff_flags_visible_without_opening_private_contents(self):
        marker = status["handoff_markers"]
        with tempfile.TemporaryDirectory() as folder:
            p = Path(folder)
            gate = p / "gate"
            receipt = p / "force-submitted"
            self.assertEqual(
                marker(gate),
                {"linux_gpu_blocked": False, "force_submission_unverified": False},
            )
            gate.touch(mode=0)
            receipt.symlink_to(gate)
            self.assertEqual(
                marker(gate),
                {
                    "linux_gpu_blocked": True if os.getuid() == 0 else None,
                    "force_submission_unverified": None,
                },
            )

    def test_usb_inventory_only_reports_controllers(self):
        inventory = status["usb_inventory"]
        with tempfile.TemporaryDirectory() as folder:
            node = Path(folder)
            for driver in ("xhci_hcd", "vfio-pci"):
                (node / driver).mkdir()
            (node / "driver").symlink_to("xhci_hcd")
            (node / "usb7/7-3").mkdir(parents=True)
            (node / "usb8").mkdir()
            (node / "usb7/7-3/idVendor").write_text("1050")
            self.assertEqual(
                inventory(node), {"driver": "xhci_hcd", "root_hubs": ["usb7", "usb8"]}
            )
            (node / "driver").unlink()
            (node / "driver").symlink_to("vfio-pci")
            self.assertEqual(inventory(node), {"driver": "vfio-pci", "root_hubs": None})

    def test_lock_file_is_not_lock_state(self):
        probe = status["flock_state"]
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "lock"
            self.assertEqual(probe(path, ""), "absent")
            self.assertFalse(path.exists())
            path.touch()
            st = path.stat()
            key = f"{os.major(st.st_dev):02x}:{os.minor(st.st_dev):02x}:{st.st_ino}"
            # The original owner PID can already be gone (inherited FD 9).
            held = f"4: FLOCK ADVISORY WRITE 9000 {key} 0 EOF"
            self.assertEqual(probe(path, held), "held")
            self.assertEqual(probe(path, held.replace(key, key + "0")), "free")
            self.assertEqual(probe(path, None), "unknown")
            alias = path.with_name("alias")
            alias.symlink_to(path)
            self.assertEqual(probe(alias, held), "unknown")

    def test_independent_lock_indicators(self):
        state = status["screen_state"]
        for args in [
            ("yes", "free", []),
            ("no", "held", []),
            ("no", "free", ["2:swaylock"]),
        ]:
            self.assertEqual(state(*args), "locked or locking")
        self.assertEqual(state(None, "free", []), "unknown")
        self.assertEqual(state("no", "unknown", []), "unknown")
        self.assertEqual(state("no", "absent", []), "no lock observed")

    @patch("http.client.HTTPConnection")
    def test_sunshine_readiness_is_not_process_state(self, connect):
        conn = connect.return_value
        response = conn.getresponse.return_value
        response.status = 200
        response.read.return_value = b"<hostname>pc</hostname><uuid>private</uuid>"
        self.assertIs(status["sunshine"](), True)
        conn.request.assert_called_once_with("GET", "/serverinfo")
        conn.close.assert_called_once()
        response.read.return_value = b"<hostname>other</hostname>"
        self.assertIs(status["sunshine"](), False)
        conn.request.side_effect = ConnectionRefusedError
        self.assertIs(status["sunshine"](), False)
        conn.request.side_effect = TimeoutError
        self.assertIsNone(status["observe"](status["sunshine"]))

    def chat(self, model, slots, after=None):
        def data(value):
            return {
                "data": [
                    {"id": name, "status": {"value": value if i == 0 else "unloaded"}}
                    for i, name in enumerate(sorted(status["MODELS"]))
                ]
            }

        calls = iter(
            [
                ("/models", data(model)),
                ("/slots", slots),
                ("/models", data(after or model)),
            ]
        )

        def get(path):
            expected, result = next(calls)
            self.assertEqual(path, expected)
            return result

        return status["chat"](get)

    def test_router(self):
        self.assertEqual(
            status["MODELS"],
            {
                "unsloth/Qwen4-35B-A3B",
                "HauhauCS/Muse-Glimmer-1.5-30B-Uncensored-HauhauCS-Aggressive",
            },
        )
        self.assertEqual(self.chat("unloaded", [])["worker"], "unloaded")
        for busy, state in [(True, "busy"), (False, "idle"), (None, "unknown")]:
            report = self.chat("loaded", [{"is_processing": busy, "prompt": "private"}])
            self.assertEqual(report["worker"], state)
            self.assertNotIn("private", str(report))

    def test_inconsistent_worker_is_not_idle(self):
        self.assertIsNone(self.chat("loaded", [], "unloaded"))
        self.assertEqual(self.chat("loaded", [])["worker"], "unknown")
        self.assertEqual(self.chat("loading", [])["worker"], "transition")
        self.assertIsNone(status["observe"](status["chat"], lambda _: {}))
        entry = {
            "id": "HauhauCS/Muse-Glimmer-1.5-30B-Uncensored-HauhauCS-Aggressive",
            "status": {"value": "loaded"},
        }
        rows = [
            {"id": name, "status": {"value": "unloaded"}} for name in status["MODELS"]
        ]
        unknown = {"id": "unknown", "status": {"value": "unloaded"}}
        for catalog in [[entry], [entry, entry], rows + [entry], rows[:-1] + [unknown]]:
            self.assertIsNone(
                status["observe"](
                    status["chat"], lambda _, rows=catalog: {"data": rows}
                )
            )
        self.assertEqual(
            self.chat("loaded", [{"is_processing": False}] * 2)["worker"], "unknown"
        )


if __name__ == "__main__":
    unittest.main()

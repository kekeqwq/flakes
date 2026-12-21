import fcntl
import importlib.util
import io
import json
from pathlib import Path
import tempfile
import types
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location("job", Path(__file__).with_name("qwen-image-job.py"))
worker = importlib.util.module_from_spec(spec)
spec.loader.exec_module(worker)


class SwitchTests(unittest.TestCase):
    def run_job(self, state, busy=False, broken=False, disconnected=False, blocked=False, selected="unsloth/Qwen4-35B-A3B"):
        self.actions = []
        self.after = state
        self.output = io.BytesIO()
        stdin = types.SimpleNamespace(buffer=io.BytesIO(json.dumps(
            {"prompt": "蓝色陶瓷杯", "width": 1024, "height": 1024}).encode() + b"\n"))
        def router(path, model=None):
            if path == "/models":
                return {"data": [{"id": name, "status": {"value": self.after if name == selected else "unloaded"}}
                                 for name in worker.MODELS]}
            if path.startswith("/slots?"):
                self.assertIn("model=" + selected.replace("/", "%2F"), path)
                return [{"is_processing": busy}]
            self.assertEqual(model, selected)
            if path == "/models/load":
                with (models.parent / ".chat-block.lock").open("rb") as f:
                    fcntl.flock(f, fcntl.LOCK_SH | fcntl.LOCK_NB)
            self.actions.append(path)
            self.after = "loaded" if path.endswith("/load") else "unloaded"
        def generate(args, _log):
            with (models.parent / ".chat-block.lock").open("rb") as f, self.assertRaises(BlockingIOError):
                fcntl.flock(f, fcntl.LOCK_SH | fcntl.LOCK_NB)
            self.actions.append("generate and exit")
            if broken:
                raise RuntimeError("worker failed")
            Path(args[args.index("-o") + 1]).write_bytes(worker.PNG + b"fixture")
        with tempfile.TemporaryDirectory() as temp:
            home = Path(temp)
            gate = home / "gpu-blocked"
            if blocked:
                gate.touch()
            models = home / ".local/share/pc-qwen-image/models"
            models.mkdir(parents=True)
            for f in ("diffusion.gguf", "text-encoder.gguf", "edit-vision.gguf", "vae.safetensors"):
                (models / f).write_bytes(b"test")
            with patch.object(worker.Path, "home", return_value=home), patch.object(worker, "router", router), \
                 patch.object(worker, "generate", generate), patch.object(worker.select, "select", return_value=([stdin] if disconnected else [], [], [])), \
                 patch.object(worker.sys, "stdin", stdin), patch.object(worker.sys, "stdout", types.SimpleNamespace(buffer=self.output)):
                worker.job("mock-sd", gate)

    def test_gpu_handoff_does_not_evict_or_spawn(self):
        with self.assertRaisesRegex(RuntimeError, "GPU handoff"):
            self.run_job("loaded", blocked=True)
        self.assertEqual(self.actions, [])
        self.assertFalse(self.output.getvalue())

    def test_catalog_must_match_the_router_before_lending_the_gpu(self):
        rows = [{"id": name, "status": {"value": "unloaded"}} for name in worker.MODELS]
        for invalid in (rows[:-1], rows + rows[:1], rows[:-1] + [dict(rows[-1], id="other")]):
            with patch.object(worker, "router", return_value={"data": invalid}):
                with self.assertRaisesRegex(RuntimeError, "unexpected PC model catalog"):
                    worker.states()

    def test_switch_and_restore(self):
        for selected in worker.MODELS:
            with self.subTest(model=selected):
                self.run_job("loaded", selected=selected)
                self.assertEqual(self.actions, ["/models/unload", "generate and exit", "/models/load"])
                self.assertEqual(self.after, "loaded")
                self.assertTrue(self.output.getvalue().startswith(worker.PNG))

    def test_restore_does_not_evict_another_client(self):
        previous, replacement, *_ = sorted(worker.MODELS)
        for state in ("loading", "loaded"):
            current = {name: "unloaded" for name in worker.MODELS}
            current[replacement] = state
            with patch.object(worker, "states", return_value=current), patch.object(worker, "router") as router:
                with self.assertRaisesRegex(RuntimeError, "refusing to evict"):
                    worker.restore(previous)
                router.assert_not_called()

    def test_rollback_on_worker_failure(self):
        with self.assertRaisesRegex(RuntimeError, "worker failed"):
            self.run_job("loaded", broken=True)
        self.assertEqual(self.actions[-1], "/models/load")
        self.assertFalse(self.output.getvalue())

    def test_busy_or_disconnected_does_not_evict(self):
        for case in ({"busy": True}, {"disconnected": True}):
            with self.assertRaises(RuntimeError):
                self.run_job("loaded", **case)
            self.assertEqual(self.actions, [])

    def test_idle_router_stays_idle(self):
        self.run_job("unloaded")
        self.assertEqual(self.actions, ["generate and exit"])


if __name__ == "__main__":
    unittest.main()

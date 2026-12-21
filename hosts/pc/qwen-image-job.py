"""Private SSH transport for Pi's image provider. stdin: one JSON line; stdout: PNG."""
import base64
from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path
import select
import signal
import subprocess
import sys
import tempfile
import time
from urllib.parse import urlencode
from urllib.request import Request, urlopen

ROUTER = "http://127.0.0.1:9931"
CATALOG = Path(__file__).parent / "../../System/Common/pi-pc-models.json"
MODELS = frozenset(json.loads(CATALOG.read_text()).values())
PNG = b"\x89PNG\r\n\x1a\n"


def router(path, model=None):
    data = json.dumps({"model": model}).encode() if model else None
    request = Request(ROUTER + path, data, {"Content-Type": "application/json"})
    with urlopen(request, timeout=25) as stream:
        return json.load(stream)


def states():
    rows = router("/models")["data"]
    current = {row["id"]: row["status"]["value"] for row in rows}
    if len(rows) != len(MODELS) or set(current) != MODELS:
        raise RuntimeError("unexpected PC model catalog")
    return current


def wait_state(model, wanted, seconds):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if states().get(model) == wanted:
            return
        time.sleep(0.35)
    raise RuntimeError(f"{model} did not reach {wanted}")


def restore(model):
    current = states()
    if current.get(model) in {"loaded", "sleeping"}:
        return
    wait_state(model, "unloaded", 45)
    if any(s != "unloaded" for s in states().values()):
        raise RuntimeError("another client loaded a model; refusing to evict it")
    router("/models/load", model)
    wait_state(model, "loaded", 150)


@contextmanager
def borrow_gpu(home):
    # Separate from .generate.lock, which also covers restoration and vpc.
    # Block new chat loads before checking the catalog, not just after unload.
    restore_id = None
    try:
        with (home / ".chat-block.lock").open("a") as block:
            fcntl.flock(block, fcntl.LOCK_EX | fcntl.LOCK_NB)
            current = states()
            active = [name for name, value in current.items() if value != "unloaded"]
            if len(active) > 1 or any(current[m] not in {"loaded", "sleeping"} for m in active):
                raise RuntimeError("chat router is busy changing models")
            model = next(iter(active), None)
            if model and current[model] == "loaded":
                slots = router("/slots?" + urlencode({"model": model, "autoload": "false"}))
                if not isinstance(slots, list) or not slots or any(s.get("is_processing") is not False for s in slots):
                    raise RuntimeError("chat model has an active request; try again later")
            if select.select([sys.stdin], [], [], 0)[0]:
                raise RuntimeError("image request disconnected before model switch")
            if model:
                restore_id = model
                router("/models/unload", model)
                wait_state(model, "unloaded", 60)
            yield
    finally:
        if restore_id:
            try:
                restore(restore_id)
            except Exception as exc:
                raise RuntimeError(f"could not restore {restore_id}; reload it in /llm ({exc})") from exc


def generate(command, log):
    # The Pi adapter keeps stdin open until the result. EOF means it cancelled or disconnected.
    with subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=log, stderr=log) as child:
        deadline = time.monotonic() + 720
        try:
            while child.poll() is None:
                if select.select([sys.stdin], [], [], 0.25)[0]:
                    raise RuntimeError("image request disconnected")
                if time.monotonic() > deadline:
                    raise RuntimeError("image generation timed out")
        finally:
            if child.poll() is None:
                child.terminate()
                try:
                    child.wait(timeout=8)
                except subprocess.TimeoutExpired:
                    child.kill()
                    child.wait()
        if child.returncode:
            raise RuntimeError(f"Vulkan image worker exited with status {child.returncode}")


def job(sd, gate=None):
    raw = sys.stdin.buffer.readline(16 * 1024 * 1024 + 1)
    if not raw.endswith(b"\n") or len(raw) > 16 * 1024 * 1024:
        raise ValueError("invalid image request size")
    request = json.loads(raw)
    prompt = request["prompt"]
    if not isinstance(prompt, str) or not prompt.strip() or len(prompt.encode()) > 16000 or "\0" in prompt:
        raise ValueError("invalid image prompt")
    width, height = request["width"], request["height"]
    if (width, height) not in {(1024, 1024), (768, 1152), (1152, 768), (768, 1344), (1344, 768), (864, 1152), (1152, 864)}:
        raise ValueError("unsupported image dimensions")
    home = Path.home() / ".local/share/pc-qwen-image"
    models = home / "models"
    files = [models / p for p in ("diffusion.gguf", "text-encoder.gguf", "edit-vision.gguf", "vae.safetensors")]
    if not all(p.is_file() and p.stat().st_size for p in files):
        raise RuntimeError("PC image weights are not ready")
    home.mkdir(parents=True, exist_ok=True)
    with (home / ".generate.lock").open("a") as lock, tempfile.TemporaryDirectory() as temp:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError("PC is already generating another image") from None
        # The switcher sets the gate and then takes this same flock before
        # touching the GPU. Keeping the check inside the flock closes races.
        if gate is not None:
            try:
                Path(gate).lstat()
            except FileNotFoundError:
                pass
            else:
                raise RuntimeError("PC GPU handoff in progress")
        output = Path(temp) / "output.png"
        args = [sd, "--diffusion-model", str(files[0]), "--llm", str(files[1]), "--vae", str(files[3]),
                "--offload-to-cpu", "--width", str(width), "--height", str(height), "--steps", "35",
                "--cfg-scale", "5.0", "--sampling-method", "er_sde", "--scheduler", "simple",
                "--negative-prompt", " ", "-p", prompt, "-o", str(output)]
        if request.get("reference"):
            ref = base64.b64decode(request["reference"], validate=True)
            if not (ref.startswith(PNG) or ref.startswith(b"\xff\xd8\xff")):
                raise ValueError("reference must be PNG or JPEG")
            path = Path(temp) / ("reference.png" if ref.startswith(PNG) else "reference.jpg")
            path.write_bytes(ref)
            args += ["--llm_vision", str(files[2]), "-r", str(path)]
        with borrow_gpu(home), tempfile.TemporaryFile() as log:
            generate(args, log)
        png = output.read_bytes()
        if not png.startswith(PNG) or len(png) > 12 * 1024 * 1024:
            raise RuntimeError("worker did not produce a valid PNG")
        sys.stdout.buffer.write(png)


def interrupted(_sig, _frame):
    raise RuntimeError("image worker interrupted")


if __name__ == "__main__":
    os.umask(0o077)
    for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, interrupted)
    try:
        job(sys.argv[1], sys.argv[2])
    except Exception as error:
        print(f"PC image job: {error}", file=sys.stderr)
        sys.exit(1)

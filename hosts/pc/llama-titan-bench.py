#!/usr/bin/env python3
"""Compare TITAN-inspired settings without changing the PC's live model router."""

import argparse
import fcntl
import json
from pathlib import Path
import random
import socket
import subprocess
import tempfile
import threading
import time
from urllib.error import URLError
from urllib.request import Request, urlopen

ROUTER = "http://127.0.0.1:9931"
VRAM = Path("/sys/class/drm/card1/device/mem_info_vram_used")
KEYS = ("RAVEN-4917", "LANTERN-6038")
PROFILES = ("baseline", "q4-ub1024", "mtp")
TITAN_PROFILE = "titan-384k"


def fetch(url, payload=None, timeout=4):
    if payload is not None:
        url = Request(url, json.dumps(payload).encode(), {"Content-Type": "application/json"})
    return urlopen(url, timeout=timeout)


def models():
    with fetch(ROUTER + "/models") as reply:
        return json.load(reply)["data"]


def model_command(args, port, profile):
    args = list(args)
    args[args.index("--port") + 1] = str(port)
    if args[args.index("--host") + 1] != "127.0.0.1":
        raise ValueError("expected a loopback worker")
    if args[args.index("--ctx-size") + 1] != "393216":
        raise ValueError("expected the 384K production baseline")
    if "--spec-type" in args:
        raise ValueError("baseline already configures speculative decoding")
    if profile in ("q4-ub1024", TITAN_PROFILE):
        ubatch = "512" if profile == TITAN_PROFILE else "1024"
        for flag, value in (("--cache-type-k", "q4_0"), ("--cache-type-v", "q4_0"), ("--ubatch-size", ubatch)):
            args[args.index(flag) + 1] = value
    if profile in ("mtp", TITAN_PROFILE):
        args.extend(("--spec-type", "draft-mtp", "--spec-draft-n-max", "3"))
    if profile == TITAN_PROFILE:
        args.extend(("--spec-draft-p-min", "-1", "--backend-sampling", "--threads", "8", "--threads-batch", "8"))
    return args


def prompt(rows):
    rng = random.Random(6038)
    palette = ("amber", "teal", "silver", "violet", "umber", "indigo", "saffron")
    lines = ["Archive inventory. Find the two verification phrases in the audited entries."]
    for i in range(rows):
        if i == rows // 8:
            lines.append(f"Audited entry A verification phrase: {KEYS[0]}.")
        if i == rows * 7 // 8:
            lines.append(f"Audited entry B verification phrase: {KEYS[1]}.")
        lines.append(f"Inventory {i:05}: shelf {rng.randrange(5000)} holds a {rng.choice(palette)} binder; "
                     f"catalog mark {rng.randrange(100000, 1000000)} and audit date {rng.randrange(1, 29)} October.")
    return "\n".join(lines) + "\nAnswer with both audited verification phrases, then briefly explain how you found them.\nAnswer:"


def completion(url, text):
    start = time.monotonic()
    first, output, timings = None, [], None
    with fetch(url + "/completion", {"prompt": text, "stream": True, "temperature": 0,
                                    "cache_prompt": False, "n_predict": 160}, timeout=1800) as reply:
        for line in reply:
            if not line.startswith(b"data:") or line.strip() == b"data: [DONE]":
                continue
            row = json.loads(line[5:])
            if row.get("content"):
                if first is None:
                    first = time.monotonic() - start
                output.append(row["content"])
            timings = row.get("timings", timings)
    if timings is None or first is None:
        raise RuntimeError("missing completion timings or generated text")
    return {"ttft_s": round(first, 3), "retrieval_hits": sum(key in "".join(output) for key in KEYS),
            "total_s": round(time.monotonic() - start, 3), "timings": timings}


def run(args, profile, sizes):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    url = f"http://127.0.0.1:{port}"
    with tempfile.TemporaryFile() as log:
        start = time.monotonic()
        worker = subprocess.Popen(model_command(args, port, profile), stdout=log, stderr=log)
        stop = threading.Event()
        stats = {"peak_vram": 0, "live_busy": False}

        def monitor():
            while not stop.is_set():
                if VRAM.exists():
                    stats["peak_vram"] = max(stats["peak_vram"], int(VRAM.read_text()))
                try:
                    busy = any(m["status"]["value"] != "unloaded" for m in models())
                except (URLError, TimeoutError):
                    busy = True
                if busy:
                    stats["live_busy"] = True
                    worker.terminate()
                    return
                stop.wait(1)

        watcher = threading.Thread(target=monitor, daemon=True)
        watcher.start()
        try:
            while worker.poll() is None and time.monotonic() - start < 180:
                try:
                    with fetch(url + "/health", timeout=1) as reply:
                        if json.load(reply)["status"] == "ok":
                            break
                except (URLError, TimeoutError):
                    pass
                time.sleep(0.25)
            else:
                raise RuntimeError("benchmark worker did not become ready")
            print(json.dumps({"profile": profile, "ready_s": round(time.monotonic() - start, 2)}), flush=True)
            for size in sizes:
                result = completion(url, prompt(size))
                print(json.dumps({"profile": profile, "rows": size, **result,
                                  "peak_total_vram_gib": round(stats["peak_vram"] / 2**30, 2)}), flush=True)
        except (OSError, RuntimeError):
            if stats["live_busy"]:
                raise SystemExit("Live router is busy or unreachable; stopped only the benchmark worker.") from None
            log.seek(max(0, log.seek(0, 2) - 5000))
            print(log.read().decode(errors="replace"), flush=True)
            raise
        finally:
            stop.set()
            watcher.join()
            worker.terminate()
            try:
                worker.wait(timeout=8)
            except subprocess.TimeoutExpired:
                worker.kill()
                worker.wait()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("model", choices=("qwen4-daslab", "qwen4-atomic"))
    parser.add_argument("--profiles", choices=(*PROFILES, TITAN_PROFILE), nargs="+", default=PROFILES)
    parser.add_argument("--rows", type=int, nargs="+", default=(2300, 6400), help="synthetic inventory rows; timings report actual token count")
    opts = parser.parse_args()
    if any(n < 16 or n > 8000 for n in opts.rows):
        parser.error("--rows must be between 16 and 8000")
    statuses = models()
    if any(m["status"]["value"] != "unloaded" for m in statuses):
        parser.exit(1, "Live models are not unloaded. Wait for current work to finish, then use /llama stop yourself.\n")
    args = next(m["status"]["args"] for m in statuses if m["id"] == opts.model)
    image_dir = Path.home() / ".local/share/pc-qwen-image"
    image_dir.mkdir(parents=True, exist_ok=True)
    with (image_dir / ".generate.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            parser.exit(1, "Image generation or another benchmark is in progress.\n")
        for profile in opts.profiles:
            run(args, profile, opts.rows)


if __name__ == "__main__":
    main()

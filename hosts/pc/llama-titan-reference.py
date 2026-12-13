#!/usr/bin/env python3
"""Linux reproduction of TITAN verify34 CAND4, separate from the daily router."""

import argparse
import ast
import fcntl
import hashlib
import json
import os
from pathlib import Path
import random
import re
import runpy
import socket
import statistics
import subprocess
import threading
import time
from types import SimpleNamespace
from urllib.error import URLError

bench = SimpleNamespace(**runpy.run_path(str(Path(__file__).with_name("llama-titan-bench.py"))))
CTX = 102400
HASHES = {
    "bench.py": "5d6035e1d05018b0e5be9bfcc6c724c4f6987c920a26c71d98c2cbc27b211675",
    "bench_matrix.py": "9d8a00980c86c205f269d58f7fd4be4adadc03dbbe422614d5311ce92c37966b",
    "gguf.py": "87620b8438502f9a73c39b44d3261dbe4eefef9b0d621c5d4a96957aa0db3ba0",
}


def json_call(url, body=None):
    with bench.fetch(url, body, timeout=1800) as reply:
        return json.load(reply)


def verified(path):
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != HASHES[path.name]:
        raise ValueError(f"unexpected upstream source hash: {path}")
    return data


def extract(path, names, globals_):
    tree = ast.parse(verified(path), filename=str(path))
    tree.body = [node for node in tree.body if
                 (isinstance(node, ast.FunctionDef) and node.name in names) or
                 (isinstance(node, ast.Assign) and any(isinstance(target, ast.Name) and target.id in names
                                                       for target in node.targets))]
    exec(compile(tree, str(path), "exec"), globals_)


def make_prompts(root, url):
    def tokenize(base, text):
        return json_call(base + "/tokenize", {"content": text})["tokens"]

    def detokenize(base, tokens):
        return json_call(base + "/detokenize", {"tokens": tokens})["content"]

    facts = {}
    extract(root / "bench.py", {"CORPUS_FACTS"}, facts)
    scope = {"random": random, "bench": SimpleNamespace(CORPUS_FACTS=facts["CORPUS_FACTS"],
                                                        tokenize=tokenize, detokenize=detokenize)}
    extract(root / "bench_matrix.py", {"WORDS", "VERBS", "_para", "build_document",
                                       "RETRIEVAL_Q", "JSON_Q", "PROSE_Q"}, scope)
    retrieval, retrieval_codes = scope["build_document"](url, 7872, seed=1000 + CTX)
    structured, structured_codes = scope["build_document"](url, 1536, seed=2000 + CTX)
    return {"retrieval": (retrieval + scope["RETRIEVAL_Q"], retrieval_codes),
            "json": (structured + scope["JSON_Q"], structured_codes),
            "prose": (structured + scope["PROSE_Q"], structured_codes)}


def warm_experts(root, shards, worker):
    reader = root / "gguf.py"
    verified(reader)
    read_gguf = runpy.run_path(str(reader))["read_gguf"]
    total = 0
    for shard in shards:
        tensors = read_gguf(str(shard)).tensors
        with shard.open("rb") as f:
            for t in sorted(tensors, key=lambda t: t.abs_offset):
                match = re.fullmatch(r"blk\.(\d+)\..*_exps\.weight", t.name)
                if not match or int(match[1]) >= 22:
                    continue
                if t.type_name.startswith("UNKNOWN_"):
                    raise RuntimeError(f"unknown expert tensor type: {t.name}")
                f.seek(t.abs_offset)
                left = t.nbytes
                while left:
                    if worker.poll() is not None:
                        raise RuntimeError("reference worker exited during expert warm-up")
                    data = f.read(min(left, 8 << 20))
                    if not data:
                        raise RuntimeError(f"short tensor read: {t.name}")
                    total += len(data)
                    left -= len(data)
    if not total:
        raise RuntimeError("no CPU expert ranges identified")
    print(json.dumps({"warmed_expert_bytes": total}), flush=True)


def process_vram(pid):
    clients = {}
    try:
        for f in Path(f"/proc/{pid}/fdinfo").iterdir():
            fields = re.findall(r"^drm-(client-id|resident-vram):\s*(\d+)", f.read_text(), flags=re.M)
            values = {key: int(n) for key, n in fields}
            if "resident-vram" in values and "client-id" in values:
                clients[values["client-id"]] = values["resident-vram"]
    except OSError:
        return None
    return sum(clients.values()) / 2**20 if clients else None


def run(root, model):
    models_dir = root.parent / "models"
    if model == "titan":
        stem = root / "Qwen4-35B-A3B-UD-Q4_K_M"
    else:
        stem = models_dir / "atomic/Qwen4-35B-A3B-Uncensored-AD-IQ3_S"
    shards = [Path(f"{stem}-{i:05d}-of-00002.gguf") for i in (1, 2)]
    if any(not p.is_file() or not p.stat().st_size for p in shards):
        raise SystemExit("Benchmark GGUF shards are not ready.")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    url = f"http://127.0.0.1:{port}"
    cmd = [str(root / "llama-server-b13016"), "-m", str(shards[0]), "-c", str(CTX),
           "-ctk", "q4_0", "-ctv", "q4_0", "-fa", "on", "-np", "1", "-ncmoe", "22", "-ngl", "99",
           "--spec-type", "draft-mtp", "--spec-draft-n-max", "3", "--spec-draft-p-min", "-1",
           "--backend-sampling", "-b", "2048", "-ub", "512", "-t", "8", "--threads-batch", "8",
           "--lazy-mode", "on", "--cache-ram", "0", "-ot", ".*per_layer_token_embd.*=CPU",
           "--host", "127.0.0.1", "--port", str(port), "--jinja", "--metrics", "--slots", "--no-webui"]
    with (root / f"{model}-worker.log").open("w") as log:
        worker = subprocess.Popen(cmd, stdout=log, stderr=log)
        stop = threading.Event()
        peak = {"process_gib": None, "total_gib": 0.0}

        def monitor():
            while not stop.is_set():
                try:
                    if any(m["status"]["value"] != "unloaded" for m in bench.models()):
                        worker.terminate()
                        return
                except (URLError, TimeoutError):
                    worker.terminate()
                    return
                vram = process_vram(worker.pid)
                if vram is not None:
                    peak["process_gib"] = max(vram, peak["process_gib"] or 0.0)
                if bench.VRAM.exists():
                    peak["total_gib"] = max(peak["total_gib"], int(bench.VRAM.read_text()) / 2**30)
                stop.wait(0.5)

        watcher = threading.Thread(target=monitor, daemon=True)
        watcher.start()
        try:
            deadline = time.monotonic() + 600
            while worker.poll() is None and time.monotonic() < deadline:
                try:
                    with bench.fetch(url + "/health", timeout=2) as reply:
                        if json.load(reply).get("status") == "ok":
                            break
                except (URLError, TimeoutError):
                    pass
                time.sleep(0.5)
            else:
                raise RuntimeError(f"reference worker did not load; see {model}-worker.log")
            props = json_call(url + "/props")
            if props.get("default_generation_settings", {}).get("n_ctx") != CTX:
                raise RuntimeError("wrong served context")
            warm_experts(root, shards, worker)
            time.sleep(5)
            prompts = make_prompts(root, url)
            results = {}
            for pass_no in range(1, 4):
                for name in ("retrieval", "json", "prose"):
                    text, keys = prompts[name]
                    retrieve = name == "retrieval"
                    for repeat in (1, 2):
                        result = json_call(url + "/completions", {"prompt": text, "n_predict": 64 if retrieve else 400,
                                           "temperature": 0 if retrieve else 0.6, "top_k": 1 if retrieve else 20,
                                           "top_p": 1.0 if retrieve else 0.95, "cache_prompt": False, "stream": False})
                        content, timings = result["content"], result["timings"]
                        cell = name + str(repeat)
                        row = {"pass": pass_no, "cell": cell, "hits": sum(k in content for k in keys), "timings": timings}
                        results.setdefault(cell, []).append(row)
                        print(json.dumps(row), flush=True)
            median = lambda cell, key: statistics.median(r["timings"][key] for r in results[cell])
            pp = median("retrieval2", "prompt_per_second")
            tg = median("retrieval2", "predicted_per_second")
            mean = statistics.mean(median(cell, "predicted_per_second") for cell in results if cell != "retrieval1")
            quality = all(r["hits"] == 3 for r in results["retrieval2"])
            print(json.dumps({"retrieval2_pp_tps": pp, "retrieval2_tg_tps": tg, "mean_tg_tps": mean,
                              "retrieval2_all_correct": quality, "peak_vram_gib": peak,
                              "speed_gate": pp >= 294.3 and tg >= 60.4 and mean >= 61.86 and quality}), flush=True)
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
    parser.add_argument("artifact_dir", type=Path)
    parser.add_argument("--model", choices=("titan", "atomic"), default="titan")
    opts = parser.parse_args()
    root = opts.artifact_dir.resolve()
    if any(m["status"]["value"] != "unloaded" for m in bench.models()):
        raise SystemExit("Live router is not unloaded; no benchmark started.")
    image = Path.home() / ".local/share/pc-qwen-image"
    image.mkdir(parents=True, exist_ok=True)
    with (image / ".generate.lock").open("a") as f:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        run(root, opts.model)


if __name__ == "__main__":
    main()

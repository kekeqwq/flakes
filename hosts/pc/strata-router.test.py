"""Exercise the deployed HTTP contract with a CPU-only stand-in for Strata."""
import json
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen


def port():
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        return s.getsockname()[1]


with tempfile.TemporaryDirectory() as d:
    root = Path(d)
    worker = root / 'mock.py'
    worker.write_text('''
import argparse, json, time
from http.server import BaseHTTPRequestHandler, HTTPServer
p = argparse.ArgumentParser()
p.add_argument('--port', type=int)
p.add_argument('--config')
a, _ = p.parse_known_args()
class H(BaseHTTPRequestHandler):
    def do_GET(self):
        from pathlib import Path
        body = ([{'is_processing': False}] if self.path == '/slots' else
                {'data': [{'id': json.loads(Path(a.config).read_text())['model_name']}]})
        self.send_response(200); self.end_headers(); self.wfile.write(json.dumps(body).encode())
    def do_POST(self):
        self.rfile.read(int(self.headers['Content-Length']))
        self.send_response(200); self.send_header('Content-Type', 'text/event-stream'); self.end_headers()
        self.wfile.write(b'data: {"token":"hi"}\\n\\n'); self.wfile.flush()
        time.sleep(.5)
        self.wfile.write(b'data: [DONE]\\n\\n')
HTTPServer(('127.0.0.1',a.port),H).serve_forever()
''')
    config = root / 'router.json'
    gate = root / 'gpu-blocked'
    route = port()
    upstream = port()
    while route == upstream:
        upstream = port()
    titan, atomic = 'unsloth/Qwen4', 'AtomicChat-Qwen4'
    models = {}
    for key, name in [('titan', titan), ('atomic', atomic)]:
        file = root / (key + '.json')
        file.write_text(json.dumps({'model_name': name}))
        models[name] = {'file': str(file), 'template': str(worker), 'required': [str(worker)]}
    config.write_text(json.dumps(dict(port=route, worker_port=upstream, server=str(worker),
                                     python=sys.executable, context=219000, models=models,
                                     gpu_handoff_gate=str(gate))))

    def req(path, model=None, expected=200, raw=False):
        data = None if model is None else json.dumps({'model': model}).encode()
        request = Request(f'http://127.0.0.1:{route}' + path, data=data)
        try:
            resp = urlopen(request, timeout=4)
        except HTTPError as exc:
            resp = exc
        assert resp.code == expected, (path, resp.code, resp.read())
        if raw:
            return resp
        with resp:
            return json.load(resp)

    def wait_status(model, status):
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            rows = {x['id']: x for x in req('/models')['data']}
            if rows[model]['status']['value'] == status:
                return rows[model]
            time.sleep(.05)
        raise AssertionError((model, status, rows))

    with subprocess.Popen([sys.executable, str(Path(__file__).with_name('strata-router.py')), str(config)],
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as process:
        try:
            for _ in range(100):
                try:
                    req('/health')
                    break
                except OSError:
                    time.sleep(.05)
            wait_status(titan, 'unloaded')
            wait_status(atomic, 'unloaded')
            assert req('/props')['models_autoload'] is False
            assert req('/props?model=unsloth%2FQwen4')['chat_template'] == worker.read_text()
            assert {row['id'] for row in req('/v1/models')['data']} == {titan, atomic}
            req('/models/load', 'unknown', expected=404)
            assert '/strata' in req('/v1/chat/completions', titan, expected=503)['error']['message']
            req('/models/load', titan)
            assert wait_status(titan, 'loaded')['meta']['n_ctx'] == 219000
            req('/models/load', atomic, expected=409)
            with req('/v1/chat/completions', titan, raw=True) as resp:
                assert resp.readline() == b'data: {"token":"hi"}\n'
                assert req('/slots?model=unsloth%2FQwen4')[0]['is_processing'] is True
                req('/v1/chat/completions', titan, expected=429)
                gate.touch()
                assert req('/health')['gpu_handoff_blocked'] is True
                req('/v1/chat/completions', titan, expected=503)
                req('/models/load', titan, expected=503)
                req('/models/unload', titan, expected=409)
                assert b'[DONE]' in resp.read()
            req('/models/unload', titan)
            wait_status(titan, 'unloaded')
            req('/models/load', atomic, expected=503)
            gate.unlink()
            assert req('/health')['gpu_handoff_blocked'] is False
            req('/models/load', atomic)
            wait_status(atomic, 'loaded')
            assert req('/models/unload', atomic)['success']
            assert req('/slots') == []
            wait_status(atomic, 'unloaded')
        finally:
            for name in (titan, atomic):
                try:
                    req('/models/unload', name)
                except (OSError, AssertionError):
                    pass
            process.terminate()
            process.wait(timeout=10)
print('Strata gateway: explicit load, one worker, streaming, busy guard and switch/unload passed')

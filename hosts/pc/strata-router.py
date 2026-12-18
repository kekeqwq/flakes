"""One on-demand Strata worker; Ollama/llama.cpp tooling is not part of the runtime.

The small llama.cpp-shaped control API is for the existing Pi and image clients.
Inference is streamed unchanged from Strata's HTTP server on private loopback.
"""
import argparse
from contextlib import contextmanager
from http.client import HTTPConnection, HTTPException
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import select
import signal
import socket
import subprocess
import sys
import threading
import time
from urllib.parse import parse_qs, urlsplit


class Rejected(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


class Router:
    def __init__(self, config):
        self.config = config
        self.lock = threading.RLock()
        self.model = self.child = None
        self.status = 'unloaded'
        self.failures = {}
        self.busy = False

    def catalog(self):
        with self.lock:
            self.reap()
            return {'object': 'list', 'data': [
                {'id': model, 'object': 'model', 'owned_by': 'strata', 'source': 'preset',
                 'can_remove': False, 'context_length': self.config['context'],
                 'meta': {'n_ctx': self.config['context']},
                 'architecture': {'input_modalities': ['text', 'image'], 'output_modalities': ['text']},
                 'status': {'value': self.status if self.model == model else 'unloaded',
                            **self.failures.get(model, {})}}
                for model in self.config['models']]}

    def reap(self):
        if self.child is not None and self.child.poll() is not None:
            self.failures[self.model] = {'failed': True, 'exit_code': self.child.returncode}
            self.kill_child()

    def kill_child(self):
        child = self.child
        if child is not None:
            def send(sig):
                try:
                    os.killpg(child.pid, sig)
                except ProcessLookupError:
                    pass
            send(signal.SIGTERM)
            try:
                child.wait(timeout=6)
            except subprocess.TimeoutExpired:
                pass
            # The wrapper and the HIP worker are in one process group. Reap
            # the wrapper even if it died before its engine finished shutting down.
            send(signal.SIGKILL)
            child.wait()
        self.child = self.model = None
        self.status = 'unloaded'

    def model_config(self, name):
        if not isinstance(name, str) or name not in self.config['models']:
            raise Rejected(404, 'unknown model')
        return self.config['models'][name]

    def handoff_blocked(self):
        path = self.config.get('gpu_handoff_gate')
        if path is None:
            return False
        try:
            Path(path).lstat()
        except FileNotFoundError:
            return False
        except OSError:
            pass  # An unreadable gate is not permission to start work.
        return True

    def require_gpu_admission(self):
        if self.handoff_blocked():
            raise Rejected(503, 'PC GPU handoff in progress')

    def load(self, name):
        spec = self.model_config(name)
        with self.lock:
            self.require_gpu_admission()
            self.reap()
            if self.model == name:
                return
            if self.model is not None:
                raise Rejected(409, 'unload the current model before loading another')
            if not all(Path(p).is_file() for p in spec['required']):
                raise Rejected(503, 'weight shards or prepared Strata pack are missing')
            cmd = [self.config['python'], self.config['server'], '--engine', 'strata',
                   '--config', spec['file'], '--host', '127.0.0.1', '--port', str(self.config['worker_port']),
                   '--offline', '--no-api-key', '--strict-model']
            self.child = subprocess.Popen(cmd, start_new_session=True, stdin=subprocess.DEVNULL)
            self.model, self.status = name, 'loading'
            self.failures.pop(name, None)
            threading.Thread(target=self.await_ready, args=(self.child, name), daemon=True).start()

    def connection(self, timeout):
        return HTTPConnection('127.0.0.1', self.config['worker_port'], timeout=timeout)

    def await_ready(self, child, name):
        deadline = time.monotonic() + 420
        while time.monotonic() < deadline:
            with self.lock:
                self.reap()
                if self.child is not child:
                    return
            ready = False
            conn = self.connection(2)
            try:
                conn.request('GET', '/v1/models')
                r = conn.getresponse()
                ready = r.status == 200 and any(x['id'] == name for x in json.load(r)['data'])
            except (OSError, HTTPException, ValueError, KeyError):
                pass
            finally:
                conn.close()
            if ready:
                with self.lock:
                    if self.child is child:
                        self.status = 'loaded'
                return
            time.sleep(.35)
        with self.lock:
            if self.child is child:
                self.failures[name] = {'failed': True}
                self.kill_child()

    def unload(self, name):
        self.model_config(name)
        with self.lock:
            self.reap()
            if self.model != name:
                return
            if self.busy:
                raise Rejected(409, 'model has an active request')
            if self.status == 'loaded':
                conn = self.connection(2)
                try:
                    conn.request('GET', '/slots')
                    resp = conn.getresponse()
                    slots = json.load(resp)
                    if resp.status != 200 or not slots or any(s.get('is_processing') is not False for s in slots):
                        raise Rejected(409, 'Strata is still handling a request')
                except (OSError, HTTPException, ValueError, TypeError):
                    raise Rejected(503, 'cannot confirm that Strata is idle') from None
                finally:
                    conn.close()
            self.kill_child()

    @contextmanager
    def inference(self, name):
        self.model_config(name)
        with self.lock:
            self.require_gpu_admission()
            self.reap()
            if self.model != name or self.status != 'loaded':
                raise Rejected(503, 'load this model in /llama first')
            if self.busy:
                raise Rejected(429, 'the PC model is already handling a request')
            self.busy = True
        try:
            yield
        finally:
            with self.lock:
                self.busy = False


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass  # Requests and prompts are not logged by the gateway.

    @property
    def router(self):
        return self.server.router

    def json(self, status, body):
        raw = json.dumps(body).encode()
        self.send_response(status)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def error(self, status, message):
        self.json(status, {'error': {'message': message, 'type': 'strata_router_error'}})

    def do_GET(self):
        uri = urlsplit(self.path)
        query = parse_qs(uri.query)
        name = query.get('model', [None])[0]
        r = self.router
        try:
            if uri.path in ('/models', '/v1/models'):
                self.json(200, r.catalog())
            elif uri.path == '/health':
                with r.lock:
                    self.json(200, {'status': 'ok', 'engine': 'strata-hip',
                                    'gpu_handoff_blocked': r.handoff_blocked()})
            elif uri.path == '/props':
                props = {'models_autoload': False,
                         'default_generation_settings': {'n_ctx': r.config['context']}, 'total_slots': 1}
                if name is not None:
                    spec = r.model_config(name)
                    try:
                        props['chat_template'] = Path(spec['template']).read_text()
                    except FileNotFoundError:
                        pass
                self.json(200, props)
            elif uri.path == '/slots':
                with r.lock:
                    r.reap()
                    slots = [{'id': 0, 'n_ctx': r.config['context'], 'is_processing': r.busy}]
                    self.json(200, slots if r.status == 'loaded' and name in (None, r.model) else [])
            else:
                # Pi falls back to catalog polling when model-progress SSE is unavailable.
                self.error(404, 'endpoint not available')
        except Rejected as exc:
            self.error(exc.status, str(exc))

    def do_POST(self):
        path = urlsplit(self.path).path
        try:
            if path not in ('/models/load', '/models/unload', '/v1/chat/completions', '/v1/messages', '/v1/messages/count_tokens'):
                raise Rejected(404, 'endpoint not available')
            try:
                size = int(self.headers.get('Content-Length', '0'))
                if not 0 < size <= 24 * 1024 * 1024:
                    raise Rejected(413, 'invalid request size')
                raw = self.rfile.read(size)
                request = json.loads(raw)
                if not isinstance(request, dict):
                    raise ValueError('not an object')
            except (ValueError, UnicodeError):
                raise Rejected(400, 'invalid JSON request') from None
            name = request.get('model')
            if path == '/models/load':
                self.router.load(name)
                self.json(200, {'success': True})
            elif path == '/models/unload':
                self.router.unload(name)
                self.json(200, {'success': True})
            else:
                with self.router.inference(name):
                    self.forward(path, raw)
        except Rejected as exc:
            self.error(exc.status, str(exc))
        except (BrokenPipeError, ConnectionResetError, TimeoutError):
            self.close_connection = True

    def forward(self, path, body):
        conn = self.router.connection(1800)
        done = threading.Event()
        started = False
        watcher = None
        try:
            conn.request('POST', path, body, {'Content-Type': 'application/json'})
            upstream = conn.sock

            def watch_client():
                # Detect Pi cancelling even before the first token arrives.
                try:
                    while not done.wait(.2):
                        if select.select([self.connection], [], [], 0)[0]:
                            if not self.connection.recv(1, socket.MSG_PEEK):
                                upstream.shutdown(socket.SHUT_RDWR)
                            return
                except OSError:
                    pass

            watcher = threading.Thread(target=watch_client, daemon=True)
            watcher.start()
            resp = conn.getresponse()
            self.send_response(resp.status)
            self.send_header('Content-Type', resp.getheader('Content-Type', 'application/json'))
            self.send_header('Connection', 'close')
            self.close_connection = True
            self.end_headers()
            started = True
            while chunk := resp.read1(65536):
                self.wfile.write(chunk)
                self.wfile.flush()
        except (OSError, HTTPException):
            if not started:
                self.error(502, 'Strata worker disconnected')
        finally:
            done.set()
            if watcher is not None:
                watcher.join(timeout=.5)
            conn.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('config', type=Path)
    args = parser.parse_args()
    router = Router(json.loads(args.config.read_text()))
    with ThreadingHTTPServer(('127.0.0.1', router.config['port']), Handler) as server:
        server.router = router
        print('Strata HIP router ready; no model preloaded', flush=True)
        server.serve_forever()


if __name__ == '__main__':
    main()

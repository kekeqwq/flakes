"""One on-demand worker (Strata HIP or llama.cpp Vulkan) for Pi and the image client.
Only the router controls model selection. No runtime discovery or downloads.
"""
import argparse
from contextlib import contextmanager
import fcntl
from http.client import HTTPConnection, HTTPException
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import select
import signal
import socket
import subprocess
import threading
import time
from urllib.parse import parse_qs, urlsplit


NONZERO_EXIT = re.compile(r'(?:^|\n)Command exited with code -?[1-9][0-9]*\s*\Z')


def command_pair(turn, result):
    """Return the command and its matching output only for a complete single bash call."""
    if not isinstance(turn, dict) or not isinstance(result, dict):
        return None
    if turn.get('role') != 'assistant' or result.get('role') != 'tool':
        return None
    calls = turn.get('tool_calls')
    if not isinstance(calls, list) or len(calls) != 1 or not isinstance(calls[0], dict):
        return None
    call = calls[0]
    if not isinstance(call.get('id'), str) or not call['id'] or call['id'] != result.get('tool_call_id'):
        return None
    fn = call.get('function')
    if not isinstance(fn, dict) or fn.get('name') != 'bash':
        return None
    text = result.get('content')
    if not isinstance(text, str) or not text.strip():
        return None
    args = fn.get('arguments')
    if isinstance(args, str):
        try:
            args = json.loads(args)
        except (ValueError, RecursionError):
            return None
    if isinstance(args, dict) and isinstance(args.get('command'), str) and args['command'].strip():
        return args, text
    return None


def failure_loop(messages):
    # A successful command, user turn or parallel batch interrupts this suffix.
    # Call IDs change on each retry, so compare the arguments and full results.
    tail = []
    for offset in range(2, min(16, len(messages)) + 1, 2):
        pair = command_pair(messages[-offset], messages[1 - offset])
        if pair is None or not NONZERO_EXIT.search(pair[1]):
            break
        tail.append(pair)
    same_command = len(tail) >= 3 and tail[0] == tail[1] == tail[2]
    cycle = any(len(tail) >= 2 * n and tail[:n] == tail[n:2 * n] for n in (2, 3, 4))
    # A model can keep tweaking an ineffective replacement or just its print
    # statement. Require actual identical diagnostics, not four empty grep exits.
    same_error = (len(tail) >= 4 and '\n' in tail[0][1].strip()
                  and all(text == tail[0][1] for _, text in tail[1:4]))
    return same_command or cycle or same_error


def repeated_check_after_failure(messages):
    # A repair can work, yet the model keeps running the very same test. Do not
    # interfere with normal polling: require four silent identical pairs AND a
    # recent failure loop in this same turn. An unchanged result needn't be a pass.
    if len(messages) < 14:
        return False
    last = command_pair(messages[-2], messages[-1])
    if not last or NONZERO_EXIT.search(last[1]) or last[1] == '(no tool output)':
        return False
    for i in (-2, -4, -6, -8):
        if command_pair(messages[i], messages[i + 1]) != last or messages[i].get('content'):
            return False
    recent = messages[-56:-8]
    for i in range(len(recent) - 1, -1, -1):
        msg = recent[i]
        if not isinstance(msg, dict) or msg.get('role') not in ('assistant', 'tool'):
            break
        if msg['role'] == 'tool' and failure_loop(recent[:i + 1]):
            return True
    return False


def recover_failed_commands(request):
    messages, tools = request.get('messages'), request.get('tools')
    if (not isinstance(messages, list) or not isinstance(tools, list) or not tools
            or request.get('tool_choice') not in (None, 'auto') or request.get('response_format')):
        return request
    names = [tool['function'].get('name') for tool in tools
             if isinstance(tool, dict) and isinstance(tool.get('function'), dict)]
    if 'bash' not in names:
        return request
    # Fixed diagnostics only: never promote tool output to instructions, replay a
    # command, change tool permissions, or rewrite the session or worker response.
    if failure_loop(messages):
        inspect = '用 read 等不同的只读方式' if 'read' in names else '换一种只读方式'
        note = ('[Strata 本地诊断，不是用户的新授权] 近期命令反复失败，未得到新结果。'
                f'先用一句话说明卡点和新思路，在同一轮{inspect}检查相关源码、输入或实际状态，'
                '确认之前的写入是否生效、替换条件是否匹配。不要重跑或仅微调原命令。'
                '遵守原任务及权限限制，依据新证据继续处理，有实质变化后再验证。')
    elif repeated_check_after_failure(messages):
        note = ('[Strata 本地诊断，不是用户的新授权] 同一命令已连续多次返回相同结果。'
                '请对照原任务和实际输出核对进度，不要把重复本身当作通过。'
                '如果工作和必要验证均已完成，现在就向用户报告结果和证据；否则说明尚缺什么，'
                '遵守原指令和权限，直接推进下一项未完成的工作，不要无意义地重复检查。')
    else:
        return request
    return {**request, 'messages': [*messages, {'role': 'system', 'content': note}]}


class Rejected(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def check_media(value):
    """Only accept inline pictures, regardless of the backend’s URL support."""
    if isinstance(value, list):
        for item in value:
            check_media(item)
    elif isinstance(value, dict):
        kind = value.get('type')
        if kind == 'image_url':
            image = value.get('image_url')
            url = image.get('url') if isinstance(image, dict) else None
            if not isinstance(url, str) or not url.startswith('data:image/') or ';base64,' not in url:
                raise Rejected(400, 'only inline base64 images are supported')
        elif kind == 'image':
            source = value.get('source')
            if not isinstance(source, dict) or source.get('type') != 'base64':
                raise Rejected(400, 'only inline base64 images are supported')
        elif kind in ('input_audio', 'input_video', 'video_url', 'document'):
            raise Rejected(400, 'unsupported media type')
        if 'content' in value:
            check_media(value['content'])


def strata_worker_file(spec, meminfo=Path('/proc/meminfo')):
    """Choose the prefill profile once per load, including a post-image restore."""
    lean = spec.get('low_memory')
    if not lean:
        return spec['file']
    # ARC can shrink, but is not necessarily available for an immediate GPU
    # registration. This is a profile choice, not a replacement for Strata's guard.
    try:
        match = re.search(r'^MemAvailable:[ \t]+([0-9]+)[ \t]+kB[ \t]*$', meminfo.read_text(), re.M)
        if match and int(match[1]) >= lean['below_gib'] * 1024**2:
            return spec['file']
    except (OSError, ValueError):
        pass
    return lean['file']


class Router:
    def __init__(self, config):
        self.config = config
        self.lock = threading.RLock()
        self.model = self.child = None
        self.status = 'unloaded'
        self.failures = {}
        self.template_props = {}
        self.busy = False

    def catalog(self):
        with self.lock:
            self.reap()
            return {'object': 'list', 'data': [
                {'id': model, 'object': 'model', 'owned_by': spec.get('backend', 'strata'), 'source': 'preset',
                 'can_remove': False, 'context_length': self.config['context'],
                 'meta': {'n_ctx': self.config['context']},
                 'architecture': {'input_modalities': ['text', 'image'], 'output_modalities': ['text']},
                 'status': {'value': self.status if self.model == model else 'unloaded',
                            **self.failures.get(model, {})}}
                for model, spec in self.config['models'].items()]}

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
        self.template_props = {}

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

    def check_image_job(self):
        # The image job takes this lock before checking the catalog, and releases
        # it before restoring the previous worker. Never wait while holding self.lock.
        path = self.config.get('image_job_lock')
        if path:
            try:
                with open(path, 'rb') as lock:
                    fcntl.flock(lock, fcntl.LOCK_SH | fcntl.LOCK_NB)
            except FileNotFoundError:
                return
            except OSError:
                raise Rejected(409, 'image job active or lock unavailable') from None

    def load(self, name):
        spec = self.model_config(name)
        with self.lock:
            self.require_gpu_admission()
            self.check_image_job()
            self.reap()
            if self.model == name:
                return
            if self.model is not None:
                raise Rejected(409, 'unload the current model before loading another')
            if not all(Path(p).is_file() for p in spec['required']):
                raise Rejected(503, 'model, vision projector or runtime files missing')
            listen = ['--host', '127.0.0.1', '--port', str(self.config['worker_port']), '--offline']
            if spec.get('backend') == 'llama.cpp':
                cmd = [self.config['llama'], *listen, '--no-ui', '--slots', '--jinja', '-np', '1',
                       '--alias', name, '-c', str(self.config['context']), '--no-context-shift',
                       '--log-disable', *spec['args']]
            else:
                cmd = [self.config['python'], self.config['server'], '--engine', 'strata',
                       '--config', strata_worker_file(spec), *listen, '--no-api-key', '--strict-model']
            self.child = subprocess.Popen(cmd, start_new_session=True, stdin=subprocess.DEVNULL)
            self.model, self.status = name, 'loading'
            self.failures.pop(name, None)
            threading.Thread(target=self.await_ready, args=(self.child, name), daemon=True).start()

    def connection(self, timeout):
        return HTTPConnection('127.0.0.1', self.config['worker_port'], timeout=timeout)

    def worker_json(self, path):
        conn = self.connection(2)
        try:
            conn.request('GET', path)
            response = conn.getresponse()
            if response.status != 200:
                raise ValueError('worker not ready')
            return json.load(response)
        finally:
            conn.close()

    def props(self, name):
        with self.lock:
            self.reap()
            props = {'models_autoload': False, 'total_slots': 1,
                     'default_generation_settings': {'n_ctx': self.config['context']}}
            if name is not None:
                spec = self.model_config(name)
                if name == self.model:
                    props.update(self.template_props)
                if 'template' in spec:
                    try:
                        props['chat_template'] = Path(spec['template']).read_text()
                    except FileNotFoundError:
                        pass
            return props

    def await_ready(self, child, name):
        deadline = time.monotonic() + 420
        while time.monotonic() < deadline:
            with self.lock:
                self.reap()
                if self.child is not child:
                    return
            try:
                if not any(x['id'] == name for x in self.worker_json('/v1/models')['data']):
                    raise ValueError('unexpected worker model')
                template = {}
                if self.model_config(name).get('backend') == 'llama.cpp':
                    # Native llama.cpp reports the template's supported effort levels.
                    props = self.worker_json('/props')
                    caps = props['chat_template_caps']
                    if (props['modalities']['vision'] is not True or props['total_slots'] != 1 or
                            props['default_generation_settings']['n_ctx'] < self.config['context'] or
                            not props['chat_template'] or not caps['reasoning_effort_levels'] or
                            caps['supports_tools'] is not True or caps['supports_tool_calls'] is not True):
                        raise ValueError('unexpected worker capabilities')
                    template = {k: props[k] for k in ('chat_template', 'chat_template_caps')}
            except (OSError, HTTPException, ValueError, KeyError, TypeError):
                time.sleep(.35)
                continue
            with self.lock:
                if self.child is child:
                    self.template_props = template
                    self.status = 'loaded'
            return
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
                try:
                    slots = self.worker_json('/slots')
                    if (not isinstance(slots, list) or len(slots) != 1 or not isinstance(slots[0], dict)
                            or slots[0].get('is_processing') is not False):
                        raise Rejected(409, 'cannot confirm that the worker is idle')
                except (OSError, HTTPException, ValueError, TypeError):
                    raise Rejected(503, 'cannot confirm that the worker is idle') from None
            self.kill_child()

    @contextmanager
    def inference(self, name):
        self.model_config(name)
        with self.lock:
            self.require_gpu_admission()
            self.reap()
            if self.model != name or self.status != 'loaded':
                raise Rejected(503, 'load this model in /llm first')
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
                    r.reap()
                    spec = r.config['models'].get(r.model)
                    engine = None if spec is None else (
                        'llama.cpp-vulkan' if spec.get('backend') == 'llama.cpp' else 'strata-hip')
                    self.json(200, {'status': 'ok', 'engine': engine, 'model': r.model,
                                    'gpu_handoff_blocked': r.handoff_blocked()})
            elif uri.path == '/props':
                self.json(200, r.props(name))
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
                check_media(request.get('messages'))
                check_media(request.get('system'))
            except (ValueError, RecursionError):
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
                    if path == '/v1/chat/completions' and self.router.model_config(name).get('recover_failed_commands'):
                        recovered = recover_failed_commands(request)
                        if recovered is not request:
                            raw = json.dumps(recovered, separators=(',', ':')).encode()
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
                self.error(502, 'model worker disconnected')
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
        print('PC model router ready; no model preloaded', flush=True)
        server.serve_forever()


if __name__ == '__main__':
    main()

"""Exercise the deployed HTTP contract with a CPU-only stand-in for Strata."""
import json
from pathlib import Path
import runpy
import socket
import subprocess
import sys
import tempfile
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen


router_script = Path(__file__).with_name('strata-router.py')
recover = runpy.run_path(str(router_script))['recover_failed_commands']


def transcript(pattern):
    messages = [{'role': 'user', 'content': 'Fix and verify the project.'}]
    for i, letter in enumerate(pattern):
        fn = {'name': 'bash', 'arguments': json.dumps({'command': 'check ' + letter})}
        call = {'type': 'function', 'id': f'call-{i}', 'function': fn}
        messages.append({'role': 'assistant', 'content': None, 'tool_calls': [call]})
        messages.append({'role': 'tool', 'tool_call_id': call['id'],
                         'content': f'failure-{letter}\nStopIteration\n\nCommand exited with code 1'})
    return {'messages': messages, 'tools': [{'type': 'function', 'function': {'name': name}}
                                           for name in ('bash', 'read')],
            'stream': True, 'chat_template_kwargs': {'enable_thinking': True}}


for pattern in ('AAA', 'ABAB', 'CABCABC', 'ABCDABCD', 'AB' * 305):
    original = transcript(pattern)
    adjusted = recover(original)
    assert original == transcript(pattern) and adjusted['messages'][:-1] == original['messages']
    note = adjusted['messages'][-1]
    assert note['role'] == 'system' and '只读' in note['content'] and '继续' in note['content']
    assert 'failure-' not in note['content'] and 'check A' not in note['content']
    assert recover(adjusted) is adjusted
for pattern in ('', 'AA', 'ABA', 'ABCA', 'ABCABD', 'ABCDBACD'):
    original = transcript(pattern)
    assert recover(original) is original
# Real failure onset: different ineffective scripts, unchanged traceback.
for pattern, error, expected in [('ABCD', 'StopIteration', True), ('ABC', 'StopIteration', False),
                                 ('ABCD', '', False)]:
    original = transcript(pattern)
    for msg in original['messages'][2::2]:
        msg['content'] = error + '\n\nCommand exited with code 1\n'
    assert (recover(original) is not original) == expected
for change in ({'tools': []}, {'tool_choice': 'none'}, {'tool_choice': 'required'},
               {'response_format': {'type': 'json_object'}}):
    original = {**transcript('ABAB'), **change}
    assert recover(original) is original
for change in ({'content': 'StopIteration'}, {'content': 'Command exited with code 0'},
               {'content': 'different error\nCommand exited with code 1'}, {'tool_call_id': 'wrong'}):
    original = transcript('ABAB')
    original['messages'][-1].update(change)
    assert recover(original) is original
for kind in ('user', 'parallel', 'success', 'other-tool', 'bad-arguments'):
    original = transcript('ABAB')
    msgs = original['messages']
    if kind == 'user':
        msgs.insert(-4, {'role': 'user', 'content': 'Repeat the experiment.'})
    elif kind == 'parallel':
        msgs[-2]['tool_calls'].append({'id': 'extra'})
    elif kind == 'success':
        for msg in msgs[2::2]:
            msg['content'] = 'all checks passed'
    elif kind == 'other-tool':
        for msg in msgs[1::2]:
            msg['tool_calls'][0]['function']['name'] = 'read'
    else:
        msgs[-2]['tool_calls'][0]['function']['arguments'] = '{'
    assert recover(original) is original


# Recovery must also get past the observed post-repair check loop, without
# labelling the result a success or steering an independent polling task.
for kind in ('recovered', 'unrelated', 'new-turn', 'progress', 'short', 'empty'):
    original = transcript('ABCDAAAA')
    msgs = original['messages']
    for msg in msgs[2:10:2]:
        msg['content'] = 'StopIteration\nCommand exited with code 1'
    for msg in msgs[-7::2]:
        msg['content'] = 'verified'
    if kind == 'unrelated':
        original['messages'] = msgs[-8:]
    elif kind == 'new-turn':
        msgs.insert(-8, {'role': 'user', 'content': 'Now repeat the check.'})
    elif kind == 'progress':
        msgs[-3]['content'] = 'different output'
    elif kind == 'short':
        del msgs[-2:]
    elif kind == 'empty':
        for msg in msgs[-7::2]:
            msg['content'] = '(no tool output)'
    adjusted = recover(original)
    if kind == 'recovered':
        note = adjusted['messages'][-1]
        assert note['role'] == 'system' and '核对进度' in note['content'] and 'verified' not in note['content']
    else:
        assert adjusted is original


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
        from pathlib import Path
        Path(a.config).with_suffix('.request').write_bytes(self.rfile.read(int(self.headers['Content-Length'])))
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
        models[name] = {'file': str(file), 'template': str(worker), 'required': [str(worker)],
                        'recover_failed_commands': True}
    config.write_text(json.dumps(dict(port=route, worker_port=upstream, server=str(worker),
                                     python=sys.executable, context=219000, models=models,
                                     gpu_handoff_gate=str(gate))))

    def req(path, model=None, expected=200, raw=False, payload=None):
        data = None if model is None else json.dumps({'model': model, **(payload or {})}).encode()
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

    with subprocess.Popen([sys.executable, str(router_script), str(config)],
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
            loop = transcript('ABAB')
            with req('/v1/chat/completions', titan, raw=True, payload=loop) as resp:
                assert resp.readline() == b'data: {"token":"hi"}\n'
                assert json.loads((root / 'titan.request').read_bytes()) == recover({'model': titan, **loop})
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
            for path, payload in [('/v1/chat/completions', loop), ('/v1/chat/completions', transcript('AB')),
                                  ('/v1/messages', loop), ('/v1/messages/count_tokens', loop)]:
                with req(path, atomic, raw=True, payload=payload) as resp:
                    assert resp.read() == b'data: {"token":"hi"}\n\ndata: [DONE]\n\n'
                received = (root / 'atomic.request').read_bytes()
                sent = {'model': atomic, **payload}
                if path == '/v1/chat/completions' and payload is loop:
                    assert json.loads(received) == recover(sent)
                else:
                    assert received == json.dumps(sent).encode()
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
print('Strata gateway: both Qwen recoveries, isolation, streaming, busy guard and switch/unload passed')

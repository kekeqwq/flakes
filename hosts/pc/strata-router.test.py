"""Exercise the deployed HTTP contract with CPU-only stand-ins for both engines."""
import fcntl
import json
from pathlib import Path
import runpy
import socket
import subprocess
import sys
import tempfile
import time
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import Request, urlopen


router_script = Path(__file__).with_name('strata-router.py')
router_module = runpy.run_path(str(router_script))
recover = router_module['recover_failed_commands']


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
    choose = router_module['strata_worker_file']
    meminfo = root / 'meminfo'
    spec = {'file': 'normal', 'low_memory': {'below_gib': 30, 'file': 'lean'}}
    assert choose({'file': 'old'}, meminfo) == 'old'
    assert choose(spec, meminfo) == 'lean'  # Unreadable memory information.
    # Re-evaluate on restore, not only when the router starts. Neither free RAM
    # alone nor ARC size is a substitute for Linux's available-memory estimate.
    for available, expected in [('31457280 kB', 'normal'), ('31457279 kB', 'lean'),
                                ('0 kB', 'lean'), ('33554432 MB', 'lean'), ('?', 'lean'),
                                ('41943040 kB', 'normal')]:
        meminfo.write_text(f'MemFree: 1024 kB\nMemAvailable:    {available}\nCached: 52428800 kB\n')
        assert choose(spec, meminfo) == expected

    worker = root / 'mock.py'
    worker.write_text(f'#!{sys.executable}\n' + '''
import argparse, json, time
from pathlib import Path
from http.server import BaseHTTPRequestHandler, HTTPServer
p = argparse.ArgumentParser()
p.add_argument('--port', type=int)
p.add_argument('--config')
p.add_argument('--engine')
p.add_argument('--alias')
p.add_argument('--model')
p.add_argument('--host')
p.add_argument('-c')
p.add_argument('-np')
a, flags = p.parse_known_args()
assert a.host == '127.0.0.1' and '--offline' in flags
if a.alias:
    assert a.model and not a.config and not a.engine and a.c == '219000' and a.np == '1'
    assert flags == ['--offline', '--no-ui', '--slots', '--jinja', '--no-context-shift', '--log-disable']
else:
    assert a.config and not a.model and a.engine == 'strata'
    assert flags == ['--offline', '--no-api-key', '--strict-model']
impl = Path(a.config or a.model)
name = a.alias or json.loads(impl.read_text())['model_name']
class H(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == '/slots':
            body = [{'is_processing': impl.with_suffix('.busy').exists()}]
        elif self.path == '/props':
            body = {'modalities': {'vision': not impl.with_suffix('.blind').exists()}, 'total_slots': 1,
                    'default_generation_settings': {'n_ctx': 219136}, 'model_path': 'private',
                    'model_alias': name, 'chat_template': 'reasoning_effort ' + name,
                    'chat_template_caps': {'reasoning_effort_levels': ['low', 'medium', 'high', 'xhigh'],
                                           'supports_tools': True,
                                           'supports_tool_calls': not impl.with_suffix('.no-tools').exists()}}
            impl.with_suffix('.probe').touch()
        else:
            body = {'data': [{'id': name}]}
        self.send_response(200); self.end_headers(); self.wfile.write(json.dumps(body).encode())
    def do_POST(self):
        impl.with_suffix('.request').write_bytes(self.rfile.read(int(self.headers['Content-Length'])))
        self.send_response(200); self.send_header('Content-Type', 'text/event-stream'); self.end_headers()
        self.wfile.write(b'data: {"token":"hi"}\\n\\n'); self.wfile.flush()
        time.sleep(.5)
        self.wfile.write(b'data: [DONE]\\n\\n')
HTTPServer(('127.0.0.1',a.port),H).serve_forever()
''')
    worker.chmod(0o700)
    config = root / 'router.json'
    gate = root / 'gpu-blocked'
    image_lock = root / 'chat-block.lock'
    route = port()
    upstream = port()
    while route == upstream:
        upstream = port()
    ids = json.loads((router_script.parent / '../../System/Common/pi-pc-models.json').read_text())
    titan, muse = ids['titan'], ids['muse']
    encoded = quote(titan, safe='')
    file = root / 'titan.json'
    file.write_text(json.dumps({'model_name': titan}))
    gguf = root / 'muse.gguf'
    levels = ['low', 'medium', 'high', 'xhigh']
    models = {
        # Force the low-memory path on any test host. Only that worker file
        # exists, so both the initial HTTP load and the reload must select it.
        titan: {'file': str(root / 'unused.json'), 'template': str(worker), 'required': [str(worker)],
                'low_memory': {'below_gib': 2**40, 'file': str(file)}, 'recover_failed_commands': True},
        muse: {'backend': 'llama.cpp', 'required': [str(gguf)], 'args': ['--model', str(gguf)]},
    }
    config.write_text(json.dumps(dict(port=route, worker_port=upstream, server=str(worker), llama=str(worker),
                                     python=sys.executable, context=219000, models=models,
                                     gpu_handoff_gate=str(gate), image_job_lock=str(image_lock))))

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
            wait_status(muse, 'unloaded')
            assert req('/props')['models_autoload'] is False
            assert req('/props?model=' + encoded)['chat_template'] == worker.read_text()
            assert {row['id'] for row in req('/v1/models')['data']} == set(ids.values())
            for retired in ('unknown', 'AtomicChat/NemoChonk-Nano-95B-A7B', 'unsloth/NemoChonk-Nano-95B-A7B',
                            'AtomicChat/Qwen4-35B-A3B', 'AtomicChat-Qwen4', 'qwen4-atomic',
                            'HauhauCS/Muse-Glimmer-1.5-30B-Uncensored-HauhauCS-Aggressive',
                            'nokeepai/Muse-Glimmer-1.5-30B-Unbound'):
                req('/models/load', retired, expected=404)
            assert '/llm' in req('/v1/chat/completions', titan, expected=503)['error']['message']
            assert req('/health')['engine'] is None
            with image_lock.open('w') as lock:
                fcntl.flock(lock, fcntl.LOCK_EX)
                for name in models:
                    req('/models/load', name, expected=409)
            req('/models/load', titan)
            assert wait_status(titan, 'loaded')['meta']['n_ctx'] == 219000
            req('/models/load', muse, expected=409)
            loop = transcript('ABAB')
            with req('/v1/chat/completions', titan, raw=True, payload=loop) as resp:
                assert resp.readline() == b'data: {"token":"hi"}\n'
                assert json.loads((root / 'titan.request').read_bytes()) == recover({'model': titan, **loop})
                assert req('/slots?model=' + encoded)[0]['is_processing'] is True
                assert req('/health')['engine'] == 'strata-hip'
                req('/v1/chat/completions', titan, expected=429)
                gate.touch()
                assert req('/health')['gpu_handoff_blocked'] is True
                req('/v1/chat/completions', titan, expected=503)
                req('/models/load', titan, expected=503)
                req('/models/unload', titan, expected=409)
                assert b'[DONE]' in resp.read()
            req('/models/unload', titan)
            wait_status(titan, 'unloaded')
            req('/models/load', titan, expected=503)
            gate.unlink()
            assert req('/health')['gpu_handoff_blocked'] is False
            req('/models/load', titan)
            wait_status(titan, 'loaded')
            for path, payload in [('/v1/chat/completions', loop), ('/v1/chat/completions', transcript('AB')),
                                  ('/v1/messages', loop), ('/v1/messages/count_tokens', loop)]:
                with req(path, titan, raw=True, payload=payload) as resp:
                    assert resp.read() == b'data: {"token":"hi"}\n\ndata: [DONE]\n\n'
                received = (root / 'titan.request').read_bytes()
                sent = {'model': titan, **payload}
                if path == '/v1/chat/completions' and payload is loop:
                    assert json.loads(received) == recover(sent)
                else:
                    assert received == json.dumps(sent).encode()
            assert req('/models/unload', titan)['success']
            assert req('/slots') == []
            wait_status(titan, 'unloaded')

            def check_muse():
                props = '/props?model=' + quote(muse, safe='')
                req('/models/load', muse, expected=503)  # Missing trial does not disable Qwen.
                gguf.touch()
                blind = root / 'muse.blind'
                blind.touch()
                gate.touch()
                req('/models/load', muse, expected=503)
                gate.unlink()
                req('/models/load', muse)
                for _ in range(100):
                    if (root / 'muse.probe').exists():
                        break
                    time.sleep(.04)
                else:
                    raise AssertionError('missing capability probe')
                assert req('/slots') == [] and 'chat_template' not in req(props)
                req('/v1/chat/completions', muse, expected=503)
                no_tools = root / 'muse.no-tools'
                no_tools.touch()
                blind.unlink()
                (root / 'muse.probe').unlink()
                for _ in range(100):
                    if (root / 'muse.probe').exists():
                        break
                    time.sleep(.04)
                assert (root / 'muse.probe').exists() and req('/slots') == []
                no_tools.unlink()
                wait_status(muse, 'loaded')
                assert req('/health')['engine'] == 'llama.cpp-vulkan'
                info = req(props)
                assert info['chat_template'] == 'reasoning_effort ' + muse and 'model_path' not in info
                assert info['chat_template_caps']['reasoning_effort_levels'] == levels
                assert info['chat_template_caps']['supports_tool_calls'] is True
                req('/models/load', titan, expected=409)
                for part in [{'type': 'image_url', 'image_url': {'url': 'https://example.org/test.png'}},
                             {'type': 'image', 'source': {'type': 'url'}}, {'type': 'video_url'}]:
                    req('/v1/chat/completions', muse, expected=400, payload={'messages': [{'content': [part]}]})
                with req('/v1/chat/completions', muse, raw=True, payload=loop) as resp:
                    assert resp.readline().startswith(b'data:')
                    req('/models/unload', muse, expected=409)
                    assert b'[DONE]' in resp.read()
                assert (root / 'muse.request').read_bytes() == json.dumps({'model': muse, **loop}).encode()
                busy = root / 'muse.busy'
                busy.touch()
                req('/models/unload', muse, expected=409)
                busy.unlink()
                req('/models/unload', muse)
                assert 'chat_template' not in req(props) and req('/health')['engine'] is None

            check_muse()
        finally:
            for name in models:
                try:
                    req('/models/unload', name)
                except (OSError, AssertionError):
                    pass
            process.terminate()
            process.wait(timeout=10)
print('PC gateway: Qwen load profiles and recovery, Muse passthrough, retired IDs, vision, streaming, busy guards and unload passed')

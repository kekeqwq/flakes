#!/usr/bin/env python3
"""Serial loopback A/B on PC. Does not load/unload production or read Pi sessions."""
import argparse
import base64
import io
import json
import os
from pathlib import Path
import random
import signal
import subprocess
import threading
import time
from urllib.request import Request, urlopen

from PIL import Image

PROD = 'http://127.0.0.1:9931'
PORT = 19933
BENCH = f'http://127.0.0.1:{PORT}'
VRAM = Path('/sys/class/drm/card1/device/mem_info_vram_used')


def request(base, path, data=None, timeout=4):
    return urlopen(Request(base + path, None if data is None else json.dumps(data).encode(),
                           {'Content-Type': 'application/json'}), timeout=timeout)


def api(base, path):
    with request(base, path) as f:
        return json.load(f)


def check_idle():
    if any(m['status']['value'] != 'unloaded' for m in api(PROD, '/models')['data']):
        raise RuntimeError('Unload the idle production worker explicitly before A/B')


def log(**details):
    print(json.dumps(details), flush=True)


def corpus(rows, seed):
    rng = random.Random(seed)
    topics = ('WAL cursor', 'Wayland compositor', 'UDP tail latency', 'parser recursion',
              'scheduler queues', 'browser serialization', 'snapshot recovery', 'linker symbols')
    lines = [f'Note {rng.randrange(100000,999999)}: {rng.choice(topics)}. Compare commit '
             f'{rng.getrandbits(32):08x} against test {rng.randrange(900,9999)}. Record observed '
             f'failure, workaround, regressions and the control before merging. Score {rng.randrange(500)}.'
             for _ in range(rows)]
    lines.insert(rows // 2, 'The verification ticket for Juniper is JUNIPER-493815.')
    return '\n'.join(lines)


def ask(model, messages, limit, thinking=False, **extra):
    body = dict(model=model, messages=messages, max_tokens=limit, temperature=0, stream=True,
                stream_options={'include_usage': True}, chat_template_kwargs={'enable_thinking': thinking}, **extra)
    start = time.monotonic()
    first = last = finish = usage = None
    text, calls = [], {}
    done = False
    with request(BENCH, '/v1/chat/completions', body, timeout=300) as f:
        for raw in f:
            if not raw.startswith(b'data: '):
                continue
            if raw.strip() == b'data: [DONE]':
                done = True
                break
            obj = json.loads(raw[6:])
            if 'error' in obj:
                raise RuntimeError(obj['error'])
            usage = obj.get('usage') or usage
            for choice in obj.get('choices', []):
                finish = choice.get('finish_reason') or finish
                delta = choice.get('delta', {})
                if any(delta.get(key) for key in ('content', 'reasoning_content', 'reasoning', 'tool_calls')):
                    last = time.monotonic()
                    first = first or last
                text.append(delta.get('content') or '')
                for call in delta.get('tool_calls') or []:
                    dest = calls.setdefault(call['index'], {'id': '', 'type': 'function', 'function': {'name': '', 'arguments': ''}})
                    dest['id'] = call.get('id') or dest['id']
                    for key, val in call.get('function', {}).items():
                        dest['function'][key] += val or ''
    if not done or not finish or first is None:
        raise RuntimeError(f'incomplete stream: done={done} finish={finish} usage={usage}')
    n = (usage or {}).get('completion_tokens')
    return dict(ttft=round(first-start, 3), total=round(time.monotonic()-start, 3),
                decode=round((n-1)/(last-first), 2) if n and n > 1 and last > first else None,
                max_tokens=limit, finish=finish, usage=usage, answer=''.join(text), calls=list(calls.values()))


def run(config, name, label, root, candidate=None, long=False, recover=False):
    check_idle()
    spec = config['models'][name]
    src = Path(spec['file'])
    worker = json.loads(src.read_text())
    prefix = root / f'{label}-{name}'
    server = config['server']
    if candidate:
        worker['exe'] = str(candidate / 'bin/strata')
        worker['vision']['exe'] = str(candidate / 'bin/strata-vision')
        server = str(candidate / 'share/strata/serve/server.py')
    worker.update(log=str(prefix.with_suffix('.engine.log')), cwd=str(root))
    if recover:
        worker['reasoning_loop_recovery'] = 'recover'
    path = prefix.with_suffix('.json')
    path.write_text(json.dumps(worker))
    cmd = [config['python'], server, '--engine', 'strata', '--config', str(path), '--host',
           '127.0.0.1', '--port', str(PORT), '--offline', '--no-api-key', '--strict-model']
    done, conflict = threading.Event(), threading.Event()
    peak = int(VRAM.read_text())
    start = time.monotonic()
    with prefix.with_suffix('.server.log').open('wb') as output:
        proc = subprocess.Popen(cmd, start_new_session=True, stdout=output, stderr=subprocess.STDOUT,
                                env={**os.environ, 'XDG_CACHE_HOME': str(root/'cache')})

        def sample():
            nonlocal peak
            last = time.monotonic()
            while not done.wait(.2):
                peak = max(peak, int(VRAM.read_text()))
                if time.monotonic() - last > 3:
                    last = time.monotonic()
                    try:
                        check_idle()
                    except Exception:
                        conflict.set()
                        try:
                            os.killpg(proc.pid, signal.SIGTERM)
                        except ProcessLookupError:
                            pass
                        return

        monitor = threading.Thread(target=sample, daemon=True)
        monitor.start()
        try:
            while time.monotonic() - start < 420 and proc.poll() is None:
                try:
                    if any(m['id'] == name for m in api(BENCH, '/v1/models')['data']):
                        break
                except OSError:
                    pass
                time.sleep(.5)
            else:
                raise RuntimeError(f'worker did not become ready: {prefix}.server.log')
            log(engine=label, model=name, test='startup', seconds=round(time.monotonic()-start, 2))

            def trial(test, msg, limit=128, **kw):
                messages = ([{'role': 'user', 'content': msg}] if isinstance(msg, (str, tuple)) else msg)
                result = ask(name, messages, limit, **kw)
                log(engine=label, model=name, test=test, **result)
                return result

            trial('warmup', 'Say hello in one sentence.', 32)
            for rep in range(2):
                trial(f'prefill-{rep+1}', corpus(520, 901+rep) +
                      '\nGive the Juniper ticket, then explain why cold and warm cache measurements differ in 200 words.')
            if long:
                trial('long-retrieval', corpus(3500, 803) + '\nReturn only the Juniper verification ticket.', 48)
            red = io.BytesIO()
            Image.new('RGB', (256, 256), (235, 21, 15)).save(red, format='PNG')
            img = 'data:image/png;base64,' + base64.b64encode(red.getvalue()).decode()
            trial('vision', ({'type': 'image_url', 'image_url': {'url': img}},
                             {'type': 'text', 'text': 'Name the color in one English word.'}), 24)
            tool = {'type': 'function', 'function': {'name': 'check_build', 'description': 'Get status by build ID',
                    'parameters': {'type': 'object', 'properties': {'id': {'type': 'string'}}, 'required': ['id']}}}
            msgs = [{'role': 'user', 'content': 'Use check_build with ID Juniper and report the returned ticket.'}]
            out = trial('tool', msgs, tools=[tool])
            if out['calls']:
                call = out['calls'][0]
                trial('tool-result', msgs + [{'role': 'assistant', 'content': None, 'tool_calls': [call]},
                      {'role': 'tool', 'tool_call_id': call['id'], 'content': '{"ticket":"JUNIPER-493815"}'}], tools=[tool])
            if name == 'qwen4-atomic':
                trial('reasoning', corpus(700, 812) + '\nExplain a practical way to check Juniper and summarize in three bullets.',
                      4096, thinking=True)
        finally:
            done.set()
            monitor.join(timeout=2)
            for sig in (signal.SIGTERM, signal.SIGKILL):
                try:
                    os.killpg(proc.pid, sig)
                    proc.wait(timeout=8)
                except ProcessLookupError:
                    break
                except subprocess.TimeoutExpired:
                    continue
                break
            log(engine=label, model=name, test='resources', peak_gib=round(peak/2**30, 3), conflict=conflict.is_set())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('config', type=Path)
    parser.add_argument('candidate', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--long', action='store_true')
    parser.add_argument('--recovery-only', action='store_true')
    args = parser.parse_args()
    root = args.output.resolve()
    root.mkdir(mode=0o700, parents=True, exist_ok=False)
    config = json.loads(args.config.read_text())
    if not args.recovery_only:
        for name in ('qwen4-titan', 'qwen4-atomic'):
            for label, engine in [('baseline', None), ('candidate', args.candidate)]:
                run(config, name, label, root, engine, long=args.long)
    run(config, 'qwen4-atomic', 'candidate-recovery', root, args.candidate, recover=True)


if __name__ == '__main__':
    main()

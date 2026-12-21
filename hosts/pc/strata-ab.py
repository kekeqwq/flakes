#!/usr/bin/env python3
"""Serial loopback A/B on PC. Does not load/unload production or read Pi sessions."""
import argparse
import base64
import io
import json
import os
from pathlib import Path
import random
import runpy
import signal
import socket
import subprocess
import threading
import time
from urllib.request import Request, urlopen

from PIL import Image

PROD = 'http://127.0.0.1:9931'
PORT = 19933
BENCH = f'http://127.0.0.1:{PORT}'
VRAM = Path('/sys/bus/pci/devices/0000:0c:00.0/mem_info_vram_used')
IDS = json.loads((Path(__file__).parent / '../../System/Common/pi-pc-models.json').read_text())
LEGACY = json.loads((Path(__file__).parent / '../../System/Common/pi-pc-legacy.json').read_text())


def qwen_id(config):
    # A deployed baseline can still serve Unsloth Qwen under its old name.
    for name in (IDS['titan'], *LEGACY):
        if name in config['models']:
            return name
    raise ValueError('No matching Unsloth Qwen worker')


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


def ask(model, messages, limit, thinking=False, temperature=0, **extra):
    body = dict(model=model, messages=messages, max_tokens=limit, temperature=temperature, stream=True,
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


BUILD_TOOL = {'type': 'function', 'function': {
    'name': 'check_build', 'description': 'Get status by build ID',
    'parameters': {'type': 'object', 'properties': {'id': {'type': 'string'}}, 'required': ['id']}}}


def red_image(trial):
    png = io.BytesIO()
    Image.new('RGB', (256, 256), (235, 21, 15)).save(png, format='PNG')
    img = 'data:image/png;base64,' + base64.b64encode(png.getvalue()).decode()
    return trial('vision', ({'type': 'image_url', 'image_url': {'url': img}},
                            {'type': 'text', 'text': 'Name the color in one English word.'}), 24)


def compare_workload(trial, long):
    """Measure generation separately from correctness. No response is executed."""
    checks = {}

    def image():
        out = red_image(trial)
        checks['vision'] = out['finish'] == 'stop' and out['answer'].strip(' .!*\n').lower() == 'red'

    def tool_probe(i, build, ticket):
        msgs = [{'role': 'user', 'content': f'Use check_build with ID {build} and report the returned ticket.'}]
        out = trial(f'tool-{i}', msgs, 192, tools=[BUILD_TOOL])
        checks[f'{build}-{i}'] = False
        if out['finish'] != 'tool_calls' or len(out['calls']) != 1:
            return
        call = out['calls'][0]
        try:
            if (not call['id'] or call['function']['name'] != 'check_build' or
                    json.loads(call['function']['arguments']) != {'id': build}):
                return
        except ValueError:
            return
        result = trial(f'result-{i}', msgs + [{'role': 'assistant', 'content': None, 'tool_calls': [call]},
                       {'role': 'tool', 'tool_call_id': call['id'], 'content': json.dumps({'ticket': ticket})}],
                       256, tools=[BUILD_TOOL])
        checks[f'{build}-{i}'] = result['finish'] == 'stop' and ticket in result['answer']

    tool_probe(0, 'Juniper', 'JUNIPER-493815')
    tool_probe(1, 'Aster', 'SKY-512863')
    tool_probe(2, 'Oak', 'ICE-726439')
    calc = trial('arithmetic', 'What is 137 times 21? Respond only with the integer.', 2048,
                 thinking=True, temperature=1.0, seed=207)
    checks['arithmetic'] = calc['finish'] == 'stop' and calc['answer'].replace(',', '').strip(' .*\n') == '2877'
    # Fixed budgets: length is expected here; don't score these as finished answers.
    code = ('Write a complete Python 3 module implementing an LRU cache with TTL, explicit monotonic clock injection, '
            'per-key expiration and an RLock, then give 6 unittest cases including fake time and eviction tests. '
            'Code only, with type hints and comments.')
    chinese = '用中文给一个在维护 Python 工具的工程师写一篇技术笔记，比较多线程、异步、进程池在网络 IO、CPU 密集任务中的取舍。至少写一千字，先写三个实际例子，再量化吞吐量、尾延迟对选型的影响。'
    for i in range(3):
        seed = 207 + i
        trial(f'code-{i}', code, 384)
        trial(f'chinese-{i}', chinese, 320, temperature=0.7, seed=seed)
        msg = corpus(520, 901+i) + '\nGive the Juniper ticket, then explain why cold and warm cache measurements differ in 200 words.'
        answer = trial(f'cold-{i}', msg, 192)
        checks[f'ticket-{i}'] = 'JUNIPER-493815' in answer['answer']
        trial(f'follow-{i}', [{'role': 'user', 'content': msg}, {'role': 'assistant', 'content': answer['answer']},
                              {'role': 'user', 'content': 'Write Python benchmark code to track those metrics. Include a CLI.'}], 384,
              temperature=0.7, seed=seed)
        trial(f'thinking-{i}', code, 512, thinking=True, temperature=1.0, seed=seed)
    if long:
        lines = corpus(4220, 803).splitlines()
        lines.insert(40, 'The access label for Maple is AMBER-275834.')
        lines.insert(-42, 'The access label for Birch is GREEN-683129.')
        lines.append('Return only the Maple label, the Juniper verification ticket, and the Birch label, in order.')
        messages = [{'role': 'user', 'content': '\n'.join(lines)}]
        out = trial('long', messages, 96)
        a, b, c = (out['answer'].find(k) for k in ('AMBER-275834', 'JUNIPER-493815', 'GREEN-683129'))
        checks['long'] = out['usage']['prompt_tokens'] >= 210000 and out['finish'] == 'stop' and 0 <= a < b < c
        for i in range(3):
            messages.extend([{'role': 'assistant', 'content': out['answer']},
                             {'role': 'user', 'content': [code, chinese, 'Write a full test module for the LRU cache.'][i]}])
            out = trial(f'long-follow-{i}', messages, 384, temperature=0.7, seed=207+i)
        image()
        messages.extend([{'role': 'assistant', 'content': out['answer']},
                         {'role': 'user', 'content': 'Repeat only the original Juniper ticket.'}])
        out = trial('resume-after-image', messages, 64)
        checks['resume'] = out['finish'] == 'stop' and 'JUNIPER-493815' in out['answer']
    else:
        image()
    tool_probe(3, 'Juniper', 'JUNIPER-493815')
    return checks


def full_budget(samples):
    return {k for k, r in samples.items() if r['decode'] and r['usage']['completion_tokens'] == r['max_tokens']}


def fixed_summary(samples, keys=None):
    # First token belongs to TTFT. Never average per-request rates or count short
    # answers as full-budget samples. Include all stalls in elapsed time.
    prefixes = ('code-', 'chinese-', 'cold-', 'follow-', 'thinking-', 'long-follow-')
    runs = {k: r for k, r in samples.items() if k.startswith(prefixes)}
    if keys is None:
        keys = full_budget(runs)
    complete = [r for k, r in runs.items() if k in keys]
    tokens = sum(r['max_tokens'] - 1 for r in complete)
    seconds = sum((r['max_tokens'] - 1) / r['decode'] for r in complete)
    return dict(samples=len(complete), skipped=len(runs) - len(complete),
                decode=round(tokens / seconds, 2) if seconds else None,
                total=round(sum(r['total'] for r in complete), 3))


def run(config, name, label, root, candidate=None, long=False, recover=False, acceptance=False):
    check_idle()
    with socket.socket() as sock:
        if not sock.connect_ex(('127.0.0.1', PORT)):
            raise RuntimeError('The benchmark port is already in use')
    spec = config['models'][name]
    # Match the router's per-load decision; log the actual arm since available
    # RAM can change between trials even when both use the same router JSON.
    choose = runpy.run_path(str(Path(__file__).with_name('strata-router.py')))['strata_worker_file']
    src = Path(choose(spec))
    worker = json.loads(src.read_text())
    log(engine=label, model=name, test='profile', worker=src.name)
    if acceptance:
        args = worker['args']
        if args[args.index('--max-context') + 1] != '219000' or not all(Path(p).is_file() for p in spec['required']):
            raise RuntimeError(f'{name}: wrong context or missing pack files in {src}')
    prefix = root / f"{label}-{name.replace('/', '-')}"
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
                if time.monotonic() - last > 1:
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

            samples = {}

            def trial(test, msg, limit=128, **kw):
                messages = ([{'role': 'user', 'content': msg}] if isinstance(msg, (str, tuple)) else msg)
                result = ask(name, messages, limit, **kw)
                log(engine=label, model=name, test=test, **result)
                if acceptance:
                    if not result['usage']:
                        raise RuntimeError(f'{name}: missing usage for {test}')
                    samples[test] = result
                return result

            trial('warmup', 'Say hello in one sentence.', 32)
            if acceptance:
                checks = compare_workload(trial, long)
                if long and int(args[args.index('--conversation-cache-mib') + 1]) > 0:
                    usage = samples['resume-after-image']['usage']
                    checks['cache-restored'] = usage.get('prompt_tokens_details', {}).get('cached_tokens', 0) >= 210000
                log(engine=label, model=name, test='quality', checks=checks, fixed=fixed_summary(samples))
                return all(checks.values()), samples
            for rep in range(2):
                trial(f'prefill-{rep+1}', corpus(520, 901+rep) +
                      '\nGive the Juniper ticket, then explain why cold and warm cache measurements differ in 200 words.')
            if long:
                trial('long-retrieval', corpus(3500, 803) + '\nReturn only the Juniper verification ticket.', 48)
            red_image(trial)
            tool = BUILD_TOOL
            msgs = [{'role': 'user', 'content': 'Use check_build with ID Juniper and report the returned ticket.'}]
            out = trial('tool', msgs, tools=[tool])
            if out['calls']:
                call = out['calls'][0]
                trial('tool-result', msgs + [{'role': 'assistant', 'content': None, 'tool_calls': [call]},
                      {'role': 'tool', 'tool_call_id': call['id'], 'content': '{"ticket":"JUNIPER-493815"}'}], tools=[tool])
            if recover:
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
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--recovery-only', action='store_true')
    mode.add_argument('--compare-config', action='store_true',
                      help='candidate is a second router JSON, not just an engine; run the paired workload')
    parser.add_argument('--reverse', action='store_true', help='start with the second JSON in --compare-config')
    args = parser.parse_args()
    if args.reverse and not args.compare_config:
        parser.error('--reverse needs --compare-config')
    root = args.output.resolve()
    root.mkdir(mode=0o700, parents=True, exist_ok=False)
    config = json.loads(args.config.read_text())
    if args.compare_config:
        other = json.loads(args.candidate.read_text())
        if config['context'] != other['context'] or config['context'] != 219000:
            parser.error('the comparison requires two 219K profiles')
        arms = [('baseline', config), ('tuned', other)]
        if args.reverse:
            arms.reverse()
        passed = True
        pair = {}
        for label, profile in arms:
            ok, pair[label] = run(profile, qwen_id(profile), label, root, long=args.long, acceptance=True)
            passed &= ok
        # If either arm stopped early, exclude its counterpart as well.
        common = full_budget(pair['baseline']) & full_budget(pair['tuned'])
        log(model=IDS['titan'], test='matched', **{label: fixed_summary(rows, common) for label, rows in pair.items()})
        if not passed:
            raise SystemExit('one or more quality probes failed; inspect the paired results')
        return
    name = qwen_id(config)
    if args.recovery_only:
        run(config, name, 'candidate-recovery', root, args.candidate, recover=True)
    else:
        for label, engine in [('baseline', None), ('candidate', args.candidate)]:
            run(config, name, label, root, engine, long=args.long)


if __name__ == '__main__':
    main()

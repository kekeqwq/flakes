#!/usr/bin/env python3
"""Temporary kernel-journal mirror; not a panic-time transport."""
import argparse
import json
import socket
import subprocess
from pathlib import Path


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--probe', help='send only a non-sensitive verification marker')
    args = p.parse_args()
    target = ('192.168.2.1', 15514)
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        if args.probe:
            sock.sendto(args.probe.encode(), target)
            return
        boot = Path('/proc/sys/kernel/random/boot_id').read_text().strip()
        # No history replay, userspace logs, or implied delivery guarantee.
        with subprocess.Popen(['journalctl', '-k', '-b', '0', '-n', '0', '-f', '-o', 'json', '--no-pager'],
                              stdout=subprocess.PIPE, text=True) as follower:
            try:
                sock.sendto(f'denali-kernel-mirror-ready boot={boot}'.encode(), target)
                for line in follower.stdout:
                    row = json.loads(line)
                    if row.get('_BOOT_ID') != boot.replace('-', ''):
                        continue
                    msg = row.get('MESSAGE')
                    if isinstance(msg, str):
                        prefix = f"{boot} {row.get('__REALTIME_TIMESTAMP', '')} "
                        try:
                            sock.sendto((prefix + msg).encode()[:4096], target)
                        except OSError as exc:
                            print(f'datagram dropped: {exc}', flush=True)
            finally:
                if follower.poll() is None:
                    follower.terminate()
                follower.wait()
        raise SystemExit('kernel journal follower exited')


if __name__ == '__main__':
    main()

"""Offline checks for the noVNC bridge; never connect to a guest."""

import runpy
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

_, program, assets, host, package = sys.argv
sys.argv = [program, assets, host, package]
web = runpy.run_path(program)

headers = {
    "X-Forwarded-Host": host,
    "X-Forwarded-Proto": "https",
    "X-Forwarded-For": "100.64.1.2",
}
assert web["tailnet_request"](headers)
assert web["tailnet_request"](
    headers | {"X-Forwarded-For": "fd7a:115c:a1e0::2", "Origin": f"https://{host}"}
)
for override in (
    {"X-Forwarded-For": "192.168.1.2"},
    {"X-Forwarded-Host": "localhost"},
    {"X-Forwarded-Proto": "http"},
    {"Tailscale-Funnel-Request": "?1"},
    {"Origin": "https://different.invalid"},
):
    assert not web["tailnet_request"](headers | override)
assert (
    web["response"](200, cookie=True)
    .headers["Set-Cookie"]
    .endswith("; Secure; HttpOnly; SameSite=Strict")
)
assert 'id="pasteText"' in web["html"] and 'id="pasteSend"' in web["html"]
assert "typeKey(dest,keys[i])" in web["js"]
assert "dest.sendKey(0xffe1,'ShiftLeft',true)" in web["js"]
assert (
    "clipboard-read=(), clipboard-write=()"
    in web["response"](200).headers["Permissions-Policy"]
)
peer = web["tailscaled_peer"]
with TemporaryDirectory() as directory:
    cgroup = Path(directory) / "cgroup"
    with patch.dict(peer.__globals__, {"P": lambda *args: cgroup}):
        cgroup.write_text("0::/system.slice/tailscaled.service\n")
        assert peer(1234, 0)
        assert not peer(1234, 1000)
        cgroup.write_text("0::/system.slice/other-tailscaled.service\n")
        assert not peer(1234, 0)
        cgroup.write_text("0::/system.slice/tailscaled.service/other\n")
        assert not peer(1234, 0)
print(
    "Console peer cgroup, HTTPS origin, tailnet ingress and session cookie checks passed"
)

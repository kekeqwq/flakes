"""Private noVNC console for the runtime pc-win guest, behind Tailscale Serve."""

import asyncio
import hmac
import http
import ipaddress
import logging
import os
import re
import secrets
import socket
import stat
import struct
import sys
from http.cookies import CookieError, SimpleCookie
from pathlib import Path as P

sys.path.insert(0, sys.argv[3])  # immutable websockets package, supplied by Nix
from websockets.asyncio.server import unix_serve
from websockets.datastructures import Headers, MultipleValuesError
from websockets.exceptions import ConnectionClosed
from websockets.http11 import Response

logging.disable(logging.CRITICAL)
os.umask(0o077)
root = P(sys.argv[1])
listen = P("/run/pc-win-web/web.sock")
dest = P("/run/pc-win-console/vnc.sock")
host = sys.argv[2]
origin = "https://" + host
html = """<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><title>PC · Windows 11</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
<link rel="icon" href="data:,">
<style>
*{box-sizing:border-box}body{margin:0;color:#e8eef7;background:#0b1019;font:14px system-ui,sans-serif}
main{display:flex;height:100vh;height:100dvh;flex-direction:column}header{display:flex;align-items:center;gap:10px;padding:7px 14px;background:#161f2c;flex-wrap:wrap}
strong{font-weight:600}#state{flex:1;color:#93cdf9;min-width:60px}button{background:#243449;color:inherit;border:1px solid #415067;padding:5px 11px;border-radius:6px;cursor:pointer}button:hover{background:#325076}
#view{flex:1;min-height:0;outline:none;overflow:hidden;background:#070a10;touch-action:none}#view:fullscreen{width:100vw;height:100vh}
dialog{width:min(40rem,95vw);color:inherit;background:#161f2c;border:1px solid #415067;border-radius:8px}dialog textarea{width:100%;height:7rem;background:#0b1019;color:inherit;padding:8px}dialog menu{display:flex;gap:8px;padding:0}dialog output{color:#f5ba93}
</style></head><body><main><header><strong>PC · Windows 11</strong><span id="state">正在连接…</span><button id="cad">Ctrl + Alt + Del</button><button id="paste">粘贴文本</button><button id="again">重连</button><button id="full">全屏</button></header>
<div id="view" tabindex="-1"></div></main><dialog id="pasteDialog"><label for="pasteText">先在 Windows 内点中输入框，再把单行命令粘贴到这里。</label><textarea id="pasteText" autocomplete="off" autocapitalize="off" spellcheck="false" maxlength="2048"></textarea><p>仅可打印 ASCII，Windows 输入布局需为英文 US。不发送回车；请核对 Windows 里的内容后再执行。</p><output id="pasteState" aria-live="polite"></output><menu><button id="pasteSend">发到 Windows</button><button id="pasteCancel">取消</button></menu></dialog><script type="module" src="/ui.js"></script></body></html>"""
js = """import RFB from '/core/rfb.js';
const $=id=>document.getElementById(id), box=$('view');
let client=null,timer=null,live=false,delay=1200,stopped=false;
const pasteDialog=$('pasteDialog'), pasteText=$('pasteText'), pasteState=$('pasteState');
const pause=ms=>new Promise(resolve=>setTimeout(resolve,ms));
const printable={};
for(let i=0;i<26;i++){
 const c=String.fromCharCode(97+i), code='Key'+c.toUpperCase();
 printable[c]=[code,false,c]; printable[c.toUpperCase()]=[code,true,c];
}
const plain='1234567890-=[]'+String.fromCharCode(92)+";',./` ";
const shifted='!@#$%^&*()_+{}|:"<>?~ ';
const codes=['Digit1','Digit2','Digit3','Digit4','Digit5','Digit6','Digit7','Digit8','Digit9','Digit0','Minus','Equal','BracketLeft','BracketRight','Backslash','Semicolon','Quote','Comma','Period','Slash','Backquote','Space'];
for(let i=0;i<codes.length;i++){
 printable[plain[i]]=[codes[i],false,plain[i]];
 if(shifted[i]!==plain[i])printable[shifted[i]]=[codes[i],true,plain[i]];
}
function pasteKeys(text){
 const line=text.replace(/(?:\\r\\n|[\\r\\n])$/,'');
 if(!/^[\\x20-\\x7e]{1,2048}$/.test(line))throw Error('仅支持一行可打印 ASCII（最多 2048 字符）');
 return Array.from(line,c=>printable[c]);
}
function typeKey(dest,[code,shift,base]){
 if(shift)dest.sendKey(0xffe1,'ShiftLeft',true);
 try{dest.sendKey(base.charCodeAt(0),code)}finally{if(shift)dest.sendKey(0xffe1,'ShiftLeft',false)}
}
$('paste').onclick=()=>{
 if(!live){state('控制台未连接');return}
 pasteText.value='';pasteState.textContent='';pasteDialog.showModal();pasteText.focus();
};
$('pasteCancel').onclick=()=>pasteDialog.close();
pasteDialog.addEventListener('close',()=>{pasteText.value='';pasteState.textContent='';focus()});
$('pasteSend').onclick=async()=>{
 let keys;
 try{keys=pasteKeys(pasteText.value)}catch(e){pasteState.textContent=e.message;return}
 if(!live||!client){pasteState.textContent='控制台已断开';return}
 const dest=client;
 pasteDialog.close();
 $('paste').disabled=true;
 try{
   for(let i=0;i<keys.length;i++){
     if(client!==dest||!live||stopped){state('连接变化，已停止发送');return}
     typeKey(dest,keys[i]);
     if(i%16===15)await pause(16);
   }
   state('已发送文字 · 未按回车');
 }finally{$('paste').disabled=false;focus()}
};
function state(s){$('state').textContent=s}
function retry(){
 if(stopped)return;
 clearTimeout(timer); state('已断开，正在重连…');
 timer=setTimeout(start, delay); delay=Math.min(8000,delay*1.6);
}
function focus(){if(live)client?.focus()}
function start(){
 if(stopped)return;
 clearTimeout(timer); live=false;
 const old=client; client=null;if(old)old.disconnect();
 box.replaceChildren();
 state('正在连接…');
 try {
 const r=new RFB(box,'wss://'+location.host+'/display',{shared:false,wsProtocols:['binary']});
 client=r; r.scaleViewport=true;r.resizeSession=false;r.focusOnClick=true;r.showDotCursor=true;
 r.addEventListener('connect',()=>{if(client!==r)return;live=true;delay=1200;state('已连接 · 点击画面输入');focus()});
 r.addEventListener('disconnect',()=>{if(client!==r)return;live=false;client=null;retry()});
 }catch(e){retry()}
}
$('cad').onclick=()=>{if(live)client.sendCtrlAltDel();focus()};
$('again').onclick=()=>{delay=1200;start()};
$('full').onclick=async()=>{try{if(document.fullscreenElement)await document.exitFullscreen();else await box.requestFullscreen()}catch(e){state('当前浏览器不支持全屏')}focus()};
document.addEventListener('fullscreenchange',focus);
window.addEventListener('online',()=>{if(!live)start()});
window.addEventListener('pagehide',()=>{stopped=true;clearTimeout(timer);client?.disconnect()});
window.addEventListener('pageshow',e=>{if(e.persisted){stopped=false;start()}});
start();
"""
secret = secrets.token_hex(32)


def response(code, body="", mime="text/plain", cookie=False):
    data = body if isinstance(body, bytes) else body.encode()
    headers = Headers()
    for k, v in {
        "Cache-Control": "no-store, max-age=0",
        "Connection": "close",
        "X-Frame-Options": "DENY",
        "X-Content-Type-Options": "nosniff",
        "Referrer-Policy": "no-referrer",
        "Cross-Origin-Resource-Policy": "same-origin",
        "Permissions-Policy": "camera=(), microphone=(), geolocation=(), clipboard-read=(), clipboard-write=()",
        "Content-Security-Policy": "default-src 'none'; script-src 'self'; connect-src wss://"
        + host
        + "; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'",
        "Content-Length": str(len(data)),
        "Content-Type": mime + "; charset=utf-8",
    }.items():
        headers[k] = v
    if cookie:
        headers["Set-Cookie"] = (
            "__Host-pc-console="
            + secret
            + "; Path=/; Secure; HttpOnly; SameSite=Strict"
        )
    return Response(code, http.HTTPStatus(code).phrase, headers, data)


def authorized(req):
    ck = SimpleCookie()
    ck.load(req.headers.get("Cookie", ""))
    return "__Host-pc-console" in ck and hmac.compare_digest(
        ck["__Host-pc-console"].value, secret
    )


def tailnet_request(headers):
    # For a Unix upstream Serve replaces Host with localhost and sets these
    # forwarded headers itself. Only trust them after verifying the Unix peer.
    if (
        headers.get("X-Forwarded-Host") != host
        or headers.get("X-Forwarded-Proto") != "https"
        or headers.get("Origin", origin) != origin
        or headers.get("Tailscale-Funnel-Request") is not None
    ):
        return False
    try:
        address = ipaddress.ip_address(headers.get("X-Forwarded-For", ""))
    except ValueError:
        return False
    return any(
        address in block
        for block in (
            ipaddress.ip_network("100.64.0.0/10"),
            ipaddress.ip_network("fd7a:115c:a1e0::/48"),
        )
    )


def tailscaled_peer(pid, uid):
    # Nix wraps tailscaled and Linux truncates comm; check the peer's kernel
    # credentials and its exact systemd cgroup rather than a process name.
    return (
        pid > 1
        and uid == 0
        and (
            "0::/system.slice/tailscaled.service"
            in P("/proc", str(pid), "cgroup").read_text().splitlines()
        )
    )


def gate(conn, req):
    try:
        s = conn.transport.get_extra_info("socket")
        peer, uid, _ = struct.unpack(
            "3i", s.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12)
        )
        if not tailscaled_peer(peer, uid):
            return response(403)
        h = req.headers
        if not tailnet_request(h):
            return response(403)
        url = req.path
        if url == "/display":
            if (
                not authorized(req)
                or h.get("Origin") != origin
                or h.get("Upgrade", "").lower() != "websocket"
            ):
                return response(403)
            return None
        if "Upgrade" in h:
            return response(403)
        if url == "/":
            if h.get("Sec-Fetch-Dest") not in (None, "document"):
                return response(403)
            return response(200, html, "text/html", True)
        if not authorized(req):
            return response(403)
        if url == "/ui.js":
            return response(200, js, "text/javascript")
        if not re.fullmatch(r"/(core|vendor)/[A-Za-z0-9_./-]+\.js", url) or ".." in url:
            return response(404)
        f = (root / url[1:]).resolve()
        if not f.is_relative_to(root) or not f.is_file():
            return response(404)
        return response(200, f.read_bytes(), "text/javascript")
    except (CookieError, MultipleValuesError, OSError, ValueError, struct.error):
        return response(403)


busy = asyncio.Lock()


async def pump(ws):
    if busy.locked():
        await ws.close(1013)
        return
    async with busy:
        w = None
        tasks = []
        try:
            if not alive():
                return
            r, w = await asyncio.wait_for(asyncio.open_unix_connection(str(dest)), 5)
            peer = w.get_extra_info("socket").getsockopt(
                socket.SOL_SOCKET, socket.SO_PEERCRED, 12
            )
            if struct.unpack("3i", peer)[:2] != (pid, 301) or not alive():
                return

            async def to_peer():
                async for b in ws:
                    if not isinstance(b, bytes):
                        return
                    w.write(b)
                    await w.drain()

            async def to_page():
                while data := await r.read(131072):
                    await ws.send(data)

            tasks = [asyncio.create_task(x()) for x in (to_peer, to_page)]
            await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        except (ConnectionClosed, OSError, struct.error):
            return
        finally:
            for t in tasks:
                t.cancel()
            if w:
                w.close()
            if tasks:
                await asyncio.gather(*tasks, return_exceptions=True)


def alive():
    try:
        st = dest.lstat()
        return (
            stat.S_ISSOCK(st.st_mode)
            and (st.st_ino, st.st_uid) == (inode, 301)
            and P("/proc", str(pid)).stat().st_uid == 301
            and P("/proc", str(pid), "stat").read_text().rsplit(") ", 1)[1].split()[19]
            == tick
        )
    except (OSError, IndexError):
        return False


async def main():
    assert os.getuid() == 1000 and os.uname().nodename == "pc"
    assert (
        listen.parent.resolve() == listen.parent
        and stat.S_IMODE(listen.parent.stat().st_mode) == 0o700
        and listen.parent.stat().st_uid == 1000
    )
    assert not os.path.lexists(listen) and alive()
    loop = asyncio.get_running_loop()
    loop.set_exception_handler(lambda *_: None)
    async with unix_serve(
        pump,
        str(listen),
        process_request=gate,
        compression=None,
        subprotocols=["binary"],
        select_subprotocol=lambda _, p: "binary" if "binary" in p else None,
        ping_interval=20,
        ping_timeout=45,
        max_size=2**20,
        max_queue=16,
        close_timeout=3,
        server_header=None,
    ):
        address = os.getenv("NOTIFY_SOCKET")
        if address:
            with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as notice:
                notice.sendto(
                    b"READY=1",
                    "\0" + address[1:] if address.startswith("@") else address,
                )
        print("WEB_READY", flush=True)
        while alive():
            await asyncio.sleep(3)
    print("GUEST_LISTENER_CLOSED", flush=True)


if __name__ == "__main__":
    assert len(sys.argv) == 4
    assert re.fullmatch(r"[a-z0-9-]+\.[a-z0-9-]+\.ts\.net:8443", host)
    st = dest.lstat()
    assert stat.S_ISSOCK(st.st_mode) and st.st_uid == 301 and not st.st_mode & 7
    inode = st.st_ino
    with socket.socket(socket.AF_UNIX) as probe:
        probe.settimeout(4)
        probe.connect(str(dest))
        pid, uid, _ = struct.unpack(
            "3i", probe.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12)
        )
        assert uid == 301 and probe.recv(12, socket.MSG_WAITALL).startswith(b"RFB 003.")
    tick = P("/proc", str(pid), "stat").read_text().rsplit(") ", 1)[1].split()[19]
    asyncio.run(main())

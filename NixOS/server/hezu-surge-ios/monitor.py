"""One user's @hezu2 -> iPhone alerts. Never read Telegram Desktop's profile."""

import asyncio
import getpass
import html
import http.client
import json
import logging
import os
import re
import socket
import subprocess
import sys
import tempfile
import time
import unicodedata
import warnings
from contextlib import suppress
from datetime import datetime
from pathlib import Path
from urllib.request import urlopen

import qrcode
from telethon import TelegramClient, errors, events
from telethon.sessions import StringSession

CHANNEL = "hezu2"
SERVICE = "hezu-surge-ios.service"
STATE = Path.home() / ".local/state/hezu-surge-ios"
DEVICE = STATE / "device"
ACCOUNT = STATE / "telegram.json"
HISTORY = STATE / "history.json"
MAX_AGE = 300
PUSH_ERRORS = (OSError, http.client.HTTPException, RuntimeError, ValueError, KeyError)


class DeviceRejected(RuntimeError):
    pass


def status(message):
    # User services may have no access to the system journal.
    address = os.getenv("NOTIFY_SOCKET")
    if address:
        if address.startswith("@"):
            address = "\0" + address[1:]
        with (
            suppress(OSError),
            socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as sock,
        ):
            sock.setblocking(False)
            sock.sendto(
                f"STATUS={message} · {time.strftime('%F %T')}".encode(), address
            )


def save(path, value):
    # Private directory + umask, including during initial pairing and replacement.
    with tempfile.NamedTemporaryFile(dir=path.parent, mode="w", delete=False) as f:
        json.dump(value, f)
    os.replace(f.name, path)


def matches(text):
    s = unicodedata.normalize("NFKC", text).casefold()
    return (
        "surge" in s
        and re.search(r"(?:^|[^a-z]|surge)(?:ios|iphone)(?![a-z])", s) is not None
        and not re.search(r"已\s*[满滿]|(?<!未)[满滿]\s*[员員]", s)
    )


def public_posts(page):
    # Only post bodies/captions, never the channel title (which contains Surge).
    for block in page.split(f'data-post="{CHANNEL}/')[1:]:
        mid = int(block.split('"', 1)[0])
        date = re.search(r'<time datetime="([^"]+)"', block)
        body = re.search(
            r'<div class="tgme_widget_message_text [^>]*>(.*?)</div>', block, re.DOTALL
        )
        if body and date:
            text = re.sub(r"<br\s*/?>", "\n", body[1])
            yield (
                mid,
                datetime.fromisoformat(date[1]).timestamp(),
                html.unescape(re.sub(r"<[^>]*>", "", text)),
            )


def preview():
    with urlopen(f"https://t.me/s/{CHANNEL}", timeout=12) as response:
        posts = list(public_posts(response.read(2_000_000).decode()))
    if not posts:
        raise ValueError("no public posts")
    return posts


def bark_post(path, endpoint, data):
    conn = http.client.HTTPConnection("localhost")
    try:
        conn.sock = socket.socket(socket.AF_UNIX)
        conn.sock.settimeout(15)
        conn.sock.connect(str(path))
        conn.request(
            "POST", endpoint, json.dumps(data), {"Content-Type": "application/json"}
        )
        response = conn.getresponse()
        result = json.loads(response.read())
        if response.status != 200 or result.get("code") != 200:
            if any(
                reason in str(result)
                for reason in (
                    "BadDeviceToken",
                    "Unregistered",
                    "DeviceTokenNotForTopic",
                )
            ):
                raise DeviceRejected
            raise RuntimeError("Bark rejected request")
        return result.get("data")
    finally:
        conn.close()


def push(token, mid, text):
    # Register only on a private, short-lived local Bark socket. The device token
    # is not a public Bark key; it never goes into a URL, argv or environment.
    with tempfile.TemporaryDirectory(dir=os.environ["XDG_RUNTIME_DIR"]) as tmp:
        path = Path(tmp) / "bark.sock"
        with subprocess.Popen(
            ["bark-server", "--unix-socket", path, "--data", tmp],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        ) as server:
            try:
                for _ in range(100):
                    if path.exists():
                        break
                    if server.poll() is not None:
                        raise RuntimeError("Bark exited")
                    time.sleep(0.02)
                device = bark_post(
                    path, "/register", {"device_token": token, "device_type": "ios"}
                )
                bark_post(
                    path,
                    "/push",
                    {
                        "device_key": device["device_key"],
                        "title": "Surge iOS · 合租提醒"
                        if mid
                        else "Surge iOS · 配对测试",
                        "body": " ".join(
                            re.split(r"UID\s*[:：]", text, flags=re.IGNORECASE)[
                                0
                            ].split()
                        )[:240],
                        "url": f"https://t.me/{CHANNEL}/{mid}"
                        if mid
                        else f"https://t.me/{CHANNEL}",
                        "id": f"{CHANNEL}-{mid or 'test'}",
                        "group": "Surge iOS",
                        "level": "timeSensitive",
                        "sound": "minuet",
                    },
                )
            finally:
                server.terminate()
                try:
                    server.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    server.kill()


class Alerts:
    def __init__(self):
        self.token = json.loads(DEVICE.read_text())
        state = json.loads(HISTORY.read_text())
        self.start = state["start"]
        self.seen = set(state["seen"])
        self.lock = asyncio.Lock()
        self.delivery = "no alerts this run"

    async def consider(self, mid, published, text):
        async with self.lock:
            if (
                mid in self.seen
                or published <= self.start
                or published < time.time() - MAX_AGE
            ):
                return
            if matches(text):
                for delay in (0, 2, 5):
                    if delay:
                        await asyncio.sleep(delay)
                    try:
                        await asyncio.to_thread(push, self.token, mid, text)
                        self.delivery = f"APNs accepted: {mid}"
                        print(self.delivery)
                        break
                    except PUSH_ERRORS as exc:
                        self.delivery = f"Push failed: {mid} ({type(exc).__name__})"
                        print(self.delivery)
                else:
                    return  # Let the next reconciliation retry while still fresh.
            self.seen.add(mid)
            self.seen = set(sorted(self.seen)[-512:])
            save(HISTORY, {"start": self.start, "seen": sorted(self.seen)})


async def watch_public(alerts, *, retry_live=False):
    delay = 20
    mode = "Public fallback" if retry_live else "Public preview"
    next_retry = time.monotonic() + 120
    while not retry_live or time.monotonic() < next_retry:
        try:
            posts = await asyncio.to_thread(preview)
            delay = 20
        except (OSError, ValueError, http.client.HTTPException) as exc:
            status(f"{mode} unavailable ({type(exc).__name__})")
            delay = min(300, delay * 2)
        else:
            for post in posts:
                await alerts.consider(*post)
            status(f"{mode} @hezu2 (20s polling) · {alerts.delivery}")
        await asyncio.sleep(delay)


def telegram(api_id, api_hash, session=None):
    return TelegramClient(
        StringSession(session), api_id, api_hash, device_model="Surge iOS alerts"
    )


async def watch_live(alerts):
    client = telegram(**json.loads(ACCOUNT.read_text()))
    await client.connect()
    try:
        channel = await client.get_entity(CHANNEL)
        if channel.left:
            raise RuntimeError("not subscribed")

        async def process(message):
            await alerts.consider(
                message.id, message.date.timestamp(), message.message or ""
            )

        @client.on(events.NewMessage(chats=channel))
        async def incoming(event):
            await process(event.message)
            status(f"MTProto @hezu2 · {alerts.delivery}")

        # Repair short gaps without holding up live updates during the RPC.
        while client.is_connected():
            recent = await asyncio.wait_for(client.get_messages(channel, limit=50), 40)
            for message in reversed(recent):
                await process(message)
            status(f"MTProto @hezu2 · {alerts.delivery}")
            done, _ = await asyncio.wait([client.disconnected], timeout=90)
            if done:
                break
    finally:
        await client.disconnect()


async def watch():
    alerts = Alerts()
    if not ACCOUNT.exists():
        await watch_public(alerts)
        return
    while True:
        try:
            await watch_live(alerts)
        except (errors.RPCError, OSError, ValueError, RuntimeError) as exc:
            print(f"MTProto unavailable ({type(exc).__name__})")
        await watch_public(alerts, retry_live=True)


async def authorize(api_id, api_hash):
    client = telegram(api_id, api_hash)
    await client.connect()
    try:
        # Keep short-lived QR codes off the normal scrollback.
        print("\033[?1049h", end="")
        try:
            while True:
                qr = await client.qr_login()
                print(
                    "\033[2J\033[H用 iPhone Telegram → 设置 → 设备 → 连接桌面设备 扫码（自动刷新）"
                )
                code = qrcode.QRCode(border=3)
                code.add_data(qr.url)
                code.print_ascii(tty=True)
                try:
                    await qr.wait()
                    break
                except TimeoutError:
                    continue
                except errors.SessionPasswordNeededError:
                    await client.sign_in(
                        password=getpass.getpass("Telegram 两步验证密码（不保存）：")
                    )
                    break
        finally:
            print("\033[2J\033[?1049l", end="")
        channel = await client.get_entity(CHANNEL)
        if channel.left:
            print("请在 Telegram 中加入 @hezu2，然后回车。")
            input()
            if (await client.get_entity(CHANNEL)).left:
                await client.log_out()
                raise RuntimeError("not subscribed")
        await client.get_messages(channel, limit=1)
        session = client.session.save()
    finally:
        await client.disconnect()
    save(ACCOUNT, {"api_id": api_id, "api_hash": api_hash, "session": session})


def start_service():
    subprocess.run(["systemctl", "--user", "enable", SERVICE], check=True)
    subprocess.run(["systemctl", "--user", "restart", SERVICE], check=True)


def setup():
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        raise RuntimeError("interactive terminal required")
    warnings.simplefilter("error", getpass.GetPassWarning)
    STATE.mkdir(mode=0o700, parents=True, exist_ok=True)
    print("① iPhone Bark → 设置 → Device Token，点一下复制。不是首页的链接。")
    print("仅保存在 PC；输入不回显。不要把密钥、二维码或密码发到聊天。")
    while True:
        token = getpass.getpass(
            "Device Token（粘贴后回车，已配对可直接回车）："
        ).strip()
        if not token and DEVICE.exists():
            token = json.loads(DEVICE.read_text())
        if not re.fullmatch(r"[0-9a-fA-F]{64,160}", token):
            print("格式不符，请点 Bark 设置里的 Device Token 复制完整内容。")
            continue
        try:
            push(token, None, "这是测试通知，不是新车位。点此打开 @hezu2。")
        except DeviceRejected:
            print(
                "Apple 拒绝了这个设备标识，请重新打开 Bark 并复制 iPhone 的 Device Token。"
            )
            continue
        except PUSH_ERRORS as exc:
            print(f"测试发送未成功（{type(exc).__name__}），请重试或按 Ctrl+C 返回。")
            continue
        print("Apple 已接受测试推送，请确认 iPhone 是否收到。")
        save(DEVICE, token)
        break
    if not HISTORY.exists():
        save(HISTORY, {"start": int(time.time()), "seen": []})
    start_service()
    if ACCOUNT.exists():
        print("已沿用独立 Telegram 会话。")
        return
    print("② 已启动公开预览巡检（约 20 秒一次，网页本身可能延迟）。")
    print("请先确认该 Telegram 账号已加入 https://t.me/hezu2 。")
    print(
        "要启用实时长连接，请到 https://my.telegram.org/apps 获取自己的 API ID 和 API hash。"
    )
    print(
        "授权将创建有账号访问权限的独立 Telegram 会话，只在 PC 保存；不读取桌面端登录文件。"
    )
    api_id = getpass.getpass("API ID（回车跳过，保留网页巡检）：").strip()
    if not api_id:
        return
    api_hash = getpass.getpass("API hash：").strip()
    if not api_id.isdecimal() or not re.fullmatch(r"[0-9a-fA-F]{32}", api_hash):
        raise ValueError("invalid API credentials")
    asyncio.run(authorize(int(api_id), api_hash))
    start_service()
    print("Telegram 已授权，已切换至实时服务。")


def main():
    os.umask(0o077)
    # Avoid library diagnostics containing account data.
    logging.disable(logging.CRITICAL)
    if sys.argv[1:] == ["setup"]:
        setup()
    elif sys.argv[1:] == ["watch"]:
        asyncio.run(watch())
    elif sys.argv[1:] == ["check"]:
        posts = preview()
        print(
            "Public preview:",
            len(posts),
            "posts; matching IDs:",
            [m for m, _, t in posts if matches(t)],
        )
    else:
        sys.exit("Usage: hezu-surge-ios {setup|watch|check}")


if __name__ == "__main__":
    try:
        main()
    except (KeyboardInterrupt, EOFError):
        sys.exit("已退出配对。")
    except Exception as exc:  # noqa: BLE001 - never log RPC contents or secrets.
        sys.exit(f"hezu-surge-ios: {type(exc).__name__}")

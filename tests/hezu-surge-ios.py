"""Offline tests. No personal Telegram session, Bark device or external network."""

import asyncio
import importlib.util
import sys
import tempfile
import time
import unittest
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

sys.dont_write_bytecode = True
spec = importlib.util.spec_from_file_location("monitor", sys.argv.pop(1))
monitor = importlib.util.module_from_spec(spec)
spec.loader.exec_module(monitor)


class FilterTest(unittest.TestCase):
    def test_filter(self):
        for text in (
            "#Surge 中国，Surge IOS/年订阅",
            "surge6 iOS",
            "SURGE iPhone",
            "ＳｕｒｇｅｉＯＳ",
        ):
            self.assertTrue(monitor.matches(text), text)
        for text in (
            "Surge Mac",
            "#iOS",
            "Surge",
            "Surge Studios",
            "Surge IOS 【状态】现已满员",
            "Surge iOS 已滿員",
        ):
            self.assertFalse(monitor.matches(text), text)

    def test_body_only(self):
        page = """<title>Surge</title><div data-post="hezu2/11">
        <div class="tgme_widget_message_text js-message_text" dir="auto">iOS</div>
        <time datetime="2026-01-01T00:00:00+00:00"></time></div>
        <div data-post="hezu2/12"><div class="tgme_widget_message_text js-message_text"><a>#Surge</a><br>iOS &amp; Mac</div>
        <time datetime="2026-01-01T00:01:00+00:00"></time><button>标记满员</button></div>"""
        posts = list(monitor.public_posts(page))
        self.assertEqual([mid for mid, _, t in posts if monitor.matches(t)], [12])
        self.assertEqual(posts[1][2], "#Surge\niOS & Mac")

    def test_bark_payload(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.dict(monitor.os.environ, XDG_RUNTIME_DIR=tmp),
            patch.object(monitor.subprocess, "Popen") as popen,
            patch.object(
                monitor, "bark_post", side_effect=[{"device_key": "local"}, None]
            ) as post,
        ):
            popen.return_value.__enter__.return_value.poll.return_value = None
            with patch.object(monitor.time, "sleep"):
                monitor.push("synthetic", 12, "Surge iOS UID：000")
            self.assertIn("--unix-socket", popen.call_args.args[0])
            self.assertNotIn("synthetic", str(popen.call_args))
            _, endpoint, data = post.call_args.args
            self.assertEqual(endpoint, "/push")
            self.assertEqual(data["url"], "https://t.me/hezu2/12")
            self.assertEqual(data["body"], "Surge iOS")
            self.assertEqual(data["level"], "timeSensitive")


class DeliveryTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        for name in ("DEVICE", "HISTORY", "ACCOUNT"):
            self.enterContext(patch.object(monitor, name, root / name))
        self.enterContext(patch.object(monitor, "status"))
        self.now = int(time.time())
        monitor.save(monitor.DEVICE, "synthetic")
        monitor.save(monitor.HISTORY, {"start": self.now - 60, "seen": []})
        self.assertEqual(monitor.DEVICE.stat().st_mode & 0o777, 0o600)
        self.send = self.enterContext(patch.object(monitor, "push"))
        self.alerts = monitor.Alerts()

    async def test_start_edit_replay_restart_and_out_of_order(self):
        msg = "Surge6 iOS"
        await self.alerts.consider(22, self.now - 65, msg)
        await self.alerts.consider(23, self.now, "Mac")
        await self.alerts.consider(23, self.now, msg)
        await self.alerts.consider(25, self.now, msg)
        await self.alerts.consider(24, self.now, msg)
        await monitor.Alerts().consider(24, self.now, msg)
        self.assertEqual([c.args[1] for c in self.send.call_args_list], [25, 24])

    async def test_retry_then_reconcile(self):
        self.send.side_effect = [OSError, OSError, OSError, None]
        with patch.object(monitor.asyncio, "sleep", new_callable=AsyncMock):
            await self.alerts.consider(26, self.now, "Surge iOS")
        self.assertNotIn(26, monitor.Alerts().seen)
        await self.alerts.consider(26, self.now, "Surge iOS")
        self.assertIn(26, monitor.Alerts().seen)

    async def test_channel_update_during_reconciliation(self):
        monitor.save(monitor.ACCOUNT, {})
        client = Mock(connect=AsyncMock(), disconnect=AsyncMock())
        client.get_entity = AsyncMock(return_value=SimpleNamespace(left=False))
        client.is_connected.return_value = True
        client.disconnected = asyncio.get_running_loop().create_future()
        client.disconnected.set_result(None)
        client.on.return_value = lambda handler: setattr(client, "handler", handler)
        msg = SimpleNamespace(id=30, date=datetime.now(UTC), message="Surge iOS")

        async def recent(channel, limit):
            await client.handler(SimpleNamespace(message=msg))
            return [SimpleNamespace(id=29, date=msg.date, message="Surge Mac")]

        client.get_messages = recent
        with patch.object(monitor, "telegram", return_value=client):
            await asyncio.wait_for(monitor.watch_live(self.alerts), timeout=3)
        client.get_entity.assert_awaited_once_with("hezu2")
        self.send.assert_called_once_with("synthetic", 30, "Surge iOS")
        client.disconnect.assert_awaited_once()


unittest.main()

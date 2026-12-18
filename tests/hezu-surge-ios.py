"""Offline tests. No personal Telegram session, Bark device or external network."""

import asyncio
import importlib.util
import io
import subprocess
import sys
import tempfile
import threading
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


class GraphTest(unittest.TestCase):
    def test_login_waits_for_microsoft_but_background_delivery_is_bounded(self):
        with (
            tempfile.TemporaryDirectory() as root,
            patch.dict(
                monitor.os.environ,
                XDG_RUNTIME_DIR=root,
                HEZU_OUTLOOK="private-helper",
                DISPLAY="bad",
                DBUS_SESSION_BUS_ADDRESS="private-bus",
            ),
            patch.object(subprocess, "Popen") as popen,
        ):
            proc = popen.return_value
            proc.returncode = 0
            monitor.graph(Path(root), "login")
            proc.communicate.assert_called_once_with(None, timeout=None)
            monitor.graph(Path(root), "send", {"recipient": "secret@example.invalid"})
            self.assertEqual(proc.communicate.call_args.kwargs["timeout"], 40)
            self.assertIn(b"secret@example.invalid", proc.communicate.call_args.args[0])
            self.assertNotIn("secret@example.invalid", str(popen.call_args))
            self.assertNotIn("DISPLAY", popen.call_args.kwargs["env"])
            self.assertNotIn("DBUS_SESSION_BUS_ADDRESS", popen.call_args.kwargs["env"])
            self.assertEqual(popen.call_args.kwargs["stdout"], subprocess.DEVNULL)
            self.assertEqual(popen.call_args.kwargs["stderr"], subprocess.DEVNULL)


class DeliveryTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(monitor, "STATE", root))
        for name in ("DEVICE", "HISTORY", "ACCOUNT", "OUTLOOK"):
            self.enterContext(patch.object(monitor, name, root / name))
        self.graph = self.enterContext(patch.object(monitor, "graph"))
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

    def pair(self):
        monitor.OUTLOOK.mkdir(mode=0o700)
        monitor.save(monitor.OUTLOOK / "recipient", "test@example.invalid")

    async def test_mail_not_enabled_by_default_or_retroactive(self):
        await self.alerts.consider(41, self.now, "Surge iOS")
        self.pair()
        await self.alerts.consider(41, self.now, "Surge iOS")
        await self.alerts.consider(42, self.now, "Surge iOS 已满")
        await self.alerts.consider(43, self.now - 301, "Surge iOS")
        self.assertFalse(self.alerts.mail_tasks)
        self.graph.assert_not_called()
        self.send.assert_called_once()

    async def test_slow_mail_does_not_block_bark_or_next_post(self):
        self.pair()
        entered = asyncio.Event()
        release = threading.Event()
        loop = asyncio.get_running_loop()

        def slow(*args):
            loop.call_soon_threadsafe(entered.set)
            if not release.wait(4):
                raise TimeoutError

        self.graph.side_effect = slow
        try:
            msg = "Surge iOS UID:private-data"
            await asyncio.wait_for(self.alerts.consider(45, self.now, msg), 2)
            await asyncio.wait_for(entered.wait(), 2)
            await asyncio.wait_for(self.alerts.consider(46, self.now, msg), 2)
            self.assertEqual(self.send.call_count, 2)
            self.assertIn(45, monitor.Alerts().seen)
        finally:
            release.set()
            await asyncio.gather(*self.alerts.mail_tasks)
        self.assertEqual(self.graph.call_count, 2)
        request = self.graph.call_args_list[0].args[2]["message"]
        self.assertIn("https://t.me/hezu2/45", request["body"]["content"])
        self.assertNotIn("private-data", str(request))
        sample = monitor.Alerts().timings["45"]
        self.assertEqual(sample["mail"]["result"], "Graph accepted")
        self.assertEqual(sample["bark"]["result"], "APNs accepted")
        for secret in ("private-data", "test@example.invalid", "synthetic"):
            self.assertNotIn(secret, monitor.HISTORY.read_text())

    async def test_mail_only_once_across_failed_bark_and_restart(self):
        self.pair()
        self.send.side_effect = [OSError, OSError, OSError, None]
        with patch.object(monitor.asyncio, "sleep", new_callable=AsyncMock):
            await self.alerts.consider(47, self.now, "Surge iOS")
        await asyncio.gather(*self.alerts.mail_tasks)
        restarted = monitor.Alerts()
        self.assertNotIn(47, restarted.seen)
        await restarted.consider(47, self.now, "Surge iOS")
        await asyncio.gather(*restarted.mail_tasks)
        self.graph.assert_called_once()
        self.assertIn(47, monitor.Alerts().seen)
        self.assertEqual(restarted.timings["47"]["bark"]["attempts"], 4)

    async def test_graph_failure_keeps_bark_success_and_redacts_errors(self):
        self.pair()
        self.graph.side_effect = subprocess.CalledProcessError(10, "not-for-log")
        with patch.object(sys, "stdout", new_callable=io.StringIO) as out:
            await self.alerts.consider(48, self.now, "Surge iOS", "mtproto")
            await asyncio.gather(*self.alerts.mail_tasks)
            await monitor.Alerts().consider(48, self.now, "Surge iOS")
            monitor.show_timings()
        self.send.assert_called_once()
        self.graph.assert_called_once()
        self.assertIn("Graph failed (10)", out.getvalue())
        self.assertIn("#48 mtproto", out.getvalue())
        self.assertNotIn("not-for-log", out.getvalue())
        self.assertNotIn("not-for-log", monitor.HISTORY.read_text())

    async def test_only_retry_mail_before_submission_without_repeating_bark(self):
        self.pair()
        self.graph.side_effect = [
            subprocess.CalledProcessError(15, "login"),
            subprocess.CalledProcessError(75, "lock"),
            None,
        ]
        with patch.object(monitor.asyncio, "sleep", new_callable=AsyncMock) as wait:
            await self.alerts.consider(49, self.now, "Surge iOS")
            await asyncio.gather(*self.alerts.mail_tasks)
        self.assertEqual(wait.await_count, 2)
        self.assertEqual(self.graph.call_count, 3)
        self.send.assert_called_once()
        restarted = monitor.Alerts()
        item = restarted.timings["49"]["mail"]
        self.assertEqual(item["result"], "Graph accepted")
        self.assertEqual(item["attempts"], 3)
        restarted.resume_mail()
        self.assertFalse(restarted.mail_tasks)

    async def test_resume_only_known_safe_and_fresh_retries(self):
        self.pair()
        self.alerts.seen.update([50, 51, 52])
        for mid in (50, 51, 52):
            item = {"attempts": 1, "result": "unconfirmed", "start": self.now}
            if mid != 52:
                item.update(result="Graph failed (15)", retry_at=self.now)
            self.alerts.timings[str(mid)] = {
                "via": "public",
                "observed": self.now,
                "published": self.now - (301 if mid == 51 else 0),
                "mail": item,
            }
        self.alerts.persist()
        restarted = monitor.Alerts()
        restarted.resume_mail()
        await asyncio.gather(*restarted.mail_tasks)
        self.graph.assert_called_once()
        self.assertIn("#50", self.graph.call_args.args[2]["message"]["subject"])
        self.send.assert_not_called()
        self.assertEqual(restarted.timings["51"]["mail"]["result"], "retry skipped")
        self.assertEqual(restarted.timings["52"]["mail"]["result"], "unconfirmed")

    async def test_ambiguous_graph_failure_is_not_retried_even_if_bark_failed(self):
        self.pair()
        self.graph.side_effect = [
            subprocess.TimeoutExpired("send", 40),
            subprocess.CalledProcessError(20, "send"),
        ]
        self.send.side_effect = [OSError] * 6
        with patch.object(monitor.asyncio, "sleep", new_callable=AsyncMock):
            for mid in (53, 54):
                await self.alerts.consider(mid, self.now, "Surge iOS")
            await asyncio.gather(*self.alerts.mail_tasks)
        self.send.side_effect = None
        restarted = monitor.Alerts()
        restarted.resume_mail()
        for mid in (53, 54):
            await restarted.consider(mid, self.now, "Surge iOS")
        await asyncio.gather(*restarted.mail_tasks)
        self.assertEqual(self.graph.call_count, 2)
        self.assertEqual(self.send.call_count, 8)
        self.assertTrue({53, 54}.issubset(restarted.seen))

    async def test_test_alerts_separate_from_production(self):
        self.pair()
        before = monitor.HISTORY.read_bytes()
        await self.alerts.test()
        self.assertIsNone(self.send.call_args.args[1])
        self.assertIn("非车位", self.graph.call_args.args[2]["message"]["subject"])
        self.assertEqual(monitor.HISTORY.read_bytes(), before)

    def test_pairing_requires_fresh_process_without_sending(self):
        self.enterContext(patch.object(sys.stdin, "isatty", return_value=True))
        self.enterContext(patch.object(sys.stdout, "isatty", return_value=True))
        self.enterContext(
            patch.object(
                monitor.getpass, "getpass", return_value="test@example.invalid"
            )
        )
        self.enterContext(patch("builtins.input", return_value=""))
        self.enterContext(monitor.warnings.catch_warnings())
        self.graph.side_effect = [None, RuntimeError, None, None]
        with self.assertRaises(RuntimeError):
            monitor.setup_mail()
        self.assertFalse(monitor.OUTLOOK.exists())
        monitor.setup_mail()
        self.assertEqual(
            [c.args[1] for c in self.graph.call_args_list], ["login", "check"] * 2
        )
        self.assertEqual(monitor.OUTLOOK.stat().st_mode & 0o777, 0o700)
        for name in ("key", "recipient"):
            self.assertEqual((monitor.OUTLOOK / name).stat().st_mode & 0o777, 0o600)
        self.send.assert_not_called()

    def test_device_expiry_refreshes_in_same_session_without_saving_old_state(self):
        self.enterContext(patch.object(sys.stdin, "isatty", return_value=True))
        self.enterContext(patch.object(sys.stdout, "isatty", return_value=True))
        addresses = self.enterContext(
            patch.object(
                monitor.getpass, "getpass", side_effect=["test@example.invalid"] * 2
            )
        )
        ready = self.enterContext(patch("builtins.input", side_effect=["", ""]))
        self.enterContext(monitor.warnings.catch_warnings())
        self.graph.side_effect = [
            subprocess.CalledProcessError(13, "login"),
            None,
            None,
        ]
        monitor.setup_mail()
        self.assertEqual(addresses.call_count, 2)
        self.assertEqual(ready.call_count, 2)
        self.assertEqual(
            [c.args[1] for c in self.graph.call_args_list], ["login", "login", "check"]
        )
        self.assertNotEqual(
            self.graph.call_args_list[0].args[0], self.graph.call_args_list[1].args[0]
        )
        self.assertTrue(monitor.OUTLOOK.exists())
        self.send.assert_not_called()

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

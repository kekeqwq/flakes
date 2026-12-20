import json
import runpy
import subprocess
import sys
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, call, patch

api = runpy.run_path(
    sys.argv.pop()
    if len(sys.argv) > 1
    else str(Path(__file__).with_name("gpu-handoff.py"))
)
Refused = api["Refused"]
XML = """<domain type="kvm"><name>pc-win</name><uuid>fixture</uuid>
<os><type machine="pc-q35-11.1">hvm</type></os><devices>
<disk device="disk"><source dev="/dev/zvol/pcpool/vm/windows"/></disk>
<tpm><backend version="2.0"/></tpm><interface><source bridge="br0"/></interface>
<graphics type="vnc" socket="/run/pc-win-console/vnc.sock"/><video><model type="vga"/></video>
<controller type="pci" index="1"><address type="pci" bus="0x0" slot="0x2" function="0" multifunction="on"/></controller>
</devices></domain>"""
USB_XML = XML.replace(
    "</devices>",
    """<controller type="pci" index="6" model="pcie-root-port">
    <target chassis="6" port="0x15"/><address type="pci" domain="0" bus="0" slot="0x02" function="0x5"/>
    </controller><controller type="usb" model="qemu-xhci"/>
    <disk device="disk"><source dev="/dev/disk/by-id/fixture"/><target dev="sdc"/></disk>
    </devices>""",
)


class HandoffTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.boot = self.root / "boot"
        self.gate = self.root / "gate"
        self.env = api["candidate"].__globals__
        self.enterContext(patch.dict(self.env, USB_BOOT=self.boot, GATE=self.gate))

    def test_candidate_changes_only_runtime_placement(self):
        doc = ET.fromstring(api["candidate"](XML))
        self.assertEqual(doc.findtext("uuid"), "fixture")
        self.assertEqual(doc.find("devices/video/model").get("type"), "vga")
        devices = doc.findall("devices/hostdev")
        self.assertEqual(len(devices), 2)
        for i, dev in enumerate(devices):
            self.assertEqual(dev.get("managed"), "yes")
            self.assertEqual(dev.find("source/address").get("bus"), "0x0c")
            self.assertEqual(dev.find("source/address").get("function"), hex(i))
            self.assertEqual(dev.find("address").get("bus"), "0x07")
        self.assertEqual(devices[0].find("address").get("multifunction"), "on")
        self.assertEqual(len(ET.fromstring(XML).findall("devices/hostdev")), 0)

    def test_split_xml_only_changes_runtime_hostdev_management(self):
        build = api["candidate"]
        split = ET.fromstring(build(XML, split=True))
        hosts = split.findall("devices/hostdev")
        self.assertEqual([h.get("managed") for h in hosts], ["no", "no"])
        for h in hosts:
            h.set("managed", "yes")
        self.assertEqual(ET.tostring(split), build(XML))
        self.assertEqual(ET.fromstring(XML).findall("devices/hostdev"), [])

    def test_usb_only_adds_one_already_reserved_function_to_transient_drop(self):
        build = api["candidate"]
        options = {"split": True, "windows_control": True}
        with patch.dict(self.env, boot_usb_reserved=lambda: True):
            doc = ET.fromstring(build(USB_XML, **options))
            self.assertEqual(
                len(ET.fromstring(build(USB_XML)).findall("devices/hostdev")), 2
            )
        hosts = doc.findall("devices/hostdev")
        self.assertEqual([h.get("managed") for h in hosts], ["no", "no", "no"])
        usb = hosts[-1]
        self.assertEqual(usb.get("type"), "pci")
        self.assertEqual(
            usb.find("source/address").attrib,
            {
                "domain": "0x0000",
                "bus": "0x0e",
                "slot": "0x00",
                "function": "0x3",
            },
        )
        self.assertEqual(
            usb.find("address").attrib,
            {
                "type": "pci",
                "domain": "0x0000",
                "bus": "0x06",
                "slot": "0x00",
                "function": "0x0",
            },
        )
        self.assertNotIn(api["USB_BDF"], api["PCI"])
        doc.find("devices").remove(usb)
        self.assertEqual(ET.tostring(doc), build(USB_XML, **options))
        self.assertFalse(ET.fromstring(USB_XML).findall("devices/hostdev"))
        with self.assertRaises(Refused):
            api["change_pci_binding"](api["USB_BDF"], detach=True)

    def test_usb_requires_controlled_drop_and_free_existing_root_port(self):
        with patch.dict(self.env, boot_usb_reserved=lambda: True):
            for base in [
                XML,
                USB_XML.replace('function="0x5"', 'function="0x4"'),
                USB_XML.replace(
                    "<devices>",
                    '<devices><sound><address type="pci" bus="0x06" slot="0" function="0"/></sound>',
                ),
                USB_XML.replace("<devices>", '<devices><redirdev bus="usb"/>'),
                USB_XML.replace("<devices>", '<devices><interface type="hostdev"/>'),
            ]:
                with self.subTest(base=base), self.assertRaises(Refused):
                    api["candidate"](base, split=True, windows_control=True)

    def boot_fixture(self):
        self.mappings = {"pcroota", "pcrootb"}
        self.enterContext(
            patch.object(Path, "is_block_device", lambda p: p.name in self.mappings)
        )
        self.enterContext(patch.object(Path, "read_text", return_value="Y"))
        self.rpc = Mock(return_value=USB_XML)
        self.check = Mock()
        self.env.update(
            SPLIT_PCI=True,
            WINDOWS_CONTROL=True,
            ctl=Mock(return_value="starting"),
            string=Mock(return_value="pcpool/root zfs"),
            run=Mock(),
            assert_guest_stopped=Mock(),
            assert_guest_boot_policy=Mock(),
            verify_usb_controller=self.check,
            check_usb_storage=Mock(),
            virsh=self.rpc,
        )
        return api["reserve_boot_usb"]

    def test_stage2_reserves_once_and_never_reattaches(self):
        reserve = self.boot_fixture()
        reserve()
        self.assertTrue((self.boot / "ready").is_file())
        self.assertFalse((self.boot / "submitted").exists())
        self.assertFalse(self.gate.exists())
        with self.assertRaises(FileExistsError):
            reserve()
        self.env["run"].assert_called_once_with("modprobe", "vfio_pci")
        self.env["assert_guest_stopped"].assert_called_once_with()
        self.env["check_usb_storage"].assert_called_once_with()
        self.assertEqual(self.check.call_args_list, [call(), call(vfio=True)])
        self.assertEqual(
            self.rpc.call_args_list,
            [
                call("dumpxml", "--inactive", "pc-win", readonly=True),
                call(
                    "nodedev-detach", "pci_0000_0e_00_3", "--driver", "vfio", timeout=25
                ),
            ],
        )

    def test_running_system_missing_luks_or_wrong_root_never_claims_usb(self):
        reserve = self.boot_fixture()
        self.env["ctl"].return_value = "running"
        with self.assertRaisesRegex(Refused, "startup"):
            reserve()
        self.assertFalse(self.boot.exists())
        self.env["ctl"].return_value = "starting"
        for missing in ("pcroota", "pcrootb", "wrong-root"):
            self.env["USB_BOOT"] = self.root / missing
            self.mappings = {"pcroota", "pcrootb"} - {missing}
            if missing == "wrong-root":
                self.env["string"].return_value = "other/root zfs"
            with self.subTest(missing=missing), self.assertRaisesRegex(Refused, "LUKS"):
                reserve()
        self.rpc.assert_not_called()
        self.env["run"].assert_not_called()

    def test_stage2_refuses_busy_guest_or_storage_and_bad_guest_slot(self):
        reserve = self.boot_fixture()
        for name in ("assert_guest_stopped", "check_usb_storage"):
            self.env["USB_BOOT"] = self.root / name
            with (
                patch.dict(self.env, {name: Mock(side_effect=Refused("busy"))}),
                self.assertRaisesRegex(Refused, "busy"),
            ):
                reserve()
        self.rpc.return_value = XML
        self.env["USB_BOOT"] = self.boot
        with self.assertRaisesRegex(Refused, "root port 6"):
            reserve()
        self.assertTrue(all(c.args[0] == "dumpxml" for c in self.rpc.call_args_list))

    def test_unconfirmed_reservation_is_never_retried_or_passed_through(self):
        reserve = self.boot_fixture()
        self.rpc.side_effect = [USB_XML, subprocess.TimeoutExpired("virsh", 25)]
        with self.assertRaises(subprocess.TimeoutExpired):
            reserve()
        self.assertTrue((self.boot / "submitted").is_file())
        with self.assertRaises(FileExistsError):
            reserve()
        doc = ET.fromstring(api["candidate"](USB_XML, split=True, windows_control=True))
        self.assertEqual(len(doc.findall("devices/hostdev")), 2)
        self.assertEqual(self.rpc.call_count, 2)
        self.check.assert_called_once_with()

    def test_no_receipt_when_detach_returns_but_vfio_is_not_verified(self):
        reserve = self.boot_fixture()
        self.check.side_effect = [None, Refused("unexpected driver")]
        with self.assertRaisesRegex(Refused, "unexpected driver"):
            reserve()
        self.assertTrue((self.boot / "submitted").is_file())
        self.assertFalse(api["boot_usb_reserved"]())
        with self.assertRaises(FileExistsError):
            reserve()
        self.assertEqual(self.rpc.call_count, 2)

    def test_only_root_boot_proof_and_live_vfio_authorize_usb(self):
        import stat
        from types import SimpleNamespace

        check = api["boot_usb_reserved"]
        self.assertFalse(check())
        proof = SimpleNamespace(st_uid=1000, st_mode=stat.S_IFREG | 0o600)
        with (
            patch.object(Path, "lstat", return_value=proof),
            patch.dict(self.env, verify_usb_controller=Mock()),
        ):
            for uid, mode in (
                (1000, stat.S_IFREG | 0o600),
                (0, stat.S_IFLNK),
                (0, stat.S_IFREG | 0o622),
            ):
                proof.st_uid, proof.st_mode = uid, mode
                with self.assertRaisesRegex(Refused, "receipt"):
                    check()
            proof.st_mode = stat.S_IFREG | 0o600
            self.assertTrue(check())
            self.env["verify_usb_controller"].assert_called_once_with(vfio=True)
            self.env["verify_usb_controller"].side_effect = Refused("ownership changed")
            with self.assertRaisesRegex(Refused, "ownership changed"):
                api["candidate"](USB_XML, split=True, windows_control=True)

    def test_only_busy_storage_under_target_bdf_blocks_reservation(self):
        controller, blocks = self.root / "controller", self.root / "blocks"
        blocks.mkdir()
        mountinfo, swaps = self.root / "mountinfo", self.root / "swaps"
        swaps.write_text("Filename Type Size Used Priority\n")
        part = controller / "disk/partition"
        (part / "holders").mkdir(parents=True)
        (blocks / "8:17").symlink_to(part)
        (blocks / "8:1").symlink_to(self.root)
        mountinfo.write_text("24 1 8:1 / /mnt\n")
        check = api["check_usb_storage"]
        check(controller, blocks, mountinfo, swaps)
        mountinfo.write_text("24 1 8:17 / /mnt\n")
        with self.assertRaisesRegex(Refused, "storage in use"):
            check(controller, blocks, mountinfo, swaps)
        mountinfo.write_text("")
        (part / "holders/dm-1").touch()
        with self.assertRaisesRegex(Refused, "storage in use"):
            check(controller, blocks, mountinfo, swaps)

    def test_usb_controller_scope_and_ownership_not_peripherals(self):
        verify = api["verify_usb_controller"]
        with TemporaryDirectory() as folder:
            pci = Path(folder)
            bridge = pci / "0000:00:08.1"
            node = bridge / api["USB_BDF"]
            node.mkdir(parents=True)
            (pci / node.name).symlink_to(node)
            for i in (0, 1, 4):
                (bridge / f"0000:0e:00.{i}").mkdir()
            for driver in ("xhci_hcd", "vfio-pci"):
                (pci / driver).mkdir()
            other = pci / api["LINUX_USB_BDF"]
            other.mkdir()
            (other / "driver").symlink_to(pci / "xhci_hcd")
            (node / "driver").symlink_to(pci / "xhci_hcd")
            (bridge / "vendor").write_text("0x1022")
            (bridge / "device").write_text("0x1484")
            group = node / "iommu_group/devices"
            group.mkdir(parents=True)
            (group / node.name).symlink_to(node)
            (node / "config").write_bytes(bytes.fromhex("22109c14"))
            for key, value in {
                "vendor": "0x1022",
                "device": "0x149c",
                "class": "0x0c0330",
                "subsystem_vendor": "0x1043",
                "subsystem_device": "0x87c0",
                "driver_override": "(null)",
                "reset_method": "pm",
            }.items():
                (node / key).write_text(value)
            for hub, speed in (("usb9", "480"), ("usb10", "10000")):
                (node / hub).mkdir()
                (node / hub / "maxchild").write_text("4")
                (node / hub / "speed").write_text(speed)
            verify(pci=pci)
            for path, vendor in (("usb9/9-3", "1050"), ("usb10/10-2", "ffff")):
                (node / path).mkdir()
                (node / path / "idVendor").write_text(vendor)
            verify(pci=pci)
            for key, value in (
                ("reset_method", b"bus"),
                ("config", b"\xff" * 4),
                ("device", b"0x43ee"),
                ("driver_override", b"vfio-pci"),
                ("usb9/maxchild", b"8"),
            ):
                original = (node / key).read_bytes()
                (node / key).write_bytes(value)
                with self.subTest(key=key), self.assertRaises(Refused):
                    verify(pci=pci)
                (node / key).write_bytes(original)
            (group / other.name).symlink_to(other)
            with self.assertRaisesRegex(Refused, "not isolated"):
                verify(pci=pci)
            (group / other.name).unlink()
            (node / "driver").unlink()
            (node / "driver").symlink_to(pci / "vfio-pci")
            (node / "driver_override").write_text("vfio-pci")
            (node / "config").unlink()  # Never read live config in guest mode.
            verify(vfio=True, pci=pci)
            with self.assertRaisesRegex(Refused, "native driver"):
                verify(pci=pci)
            (other / "driver").unlink()
            (other / "driver").symlink_to(pci / "vfio-pci")
            with self.assertRaisesRegex(Refused, "Linux USB"):
                verify(vfio=True, pci=pci)

    def test_running_usb_rejects_other_controller_relocation_or_managed(self):
        verify = api["verify_runtime_xml"]
        self.gate.write_text(json.dumps({"uuid": "fixture", "windows_control": True}))
        self.env.update(
            drivers=lambda: dict.fromkeys(api["PCI"], "vfio-pci"),
            boot_usb_reserved=lambda: True,
            virsh=lambda *a, **k: USB_XML if "--inactive" in a else active,
        )
        active = live = api["candidate"](USB_XML, split=True, windows_control=True)
        self.assertEqual(verify(USB_XML, split=True), api["guest_pci"](True))
        with (
            patch.dict(self.env, boot_usb_reserved=lambda: False),
            self.assertRaises(Refused),
        ):
            verify(USB_XML, split=True)
        for old, new in (
            (b'bus="0x0e"', b'bus="0x02"'),
            (b'bus="0x06"', b'bus="0x03"'),
            (b'managed="no"', b'managed="yes"'),
            (b"</devices>", b'<hostdev type="usb"/></devices>'),
        ):
            active = live.replace(old, new)
            with self.subTest(old=old), self.assertRaises(Refused):
                verify(USB_XML, split=True)

    def test_vfio_fds_match_exact_controller_not_just_a_count(self):
        verify = api["verify_guest_fds"]
        with TemporaryDirectory() as folder:
            pci = Path(folder)
            groups, chars = {"/dev/kvm", "/dev/vfio/vfio"}, {"/dev/kvm", "/dev/iommu"}
            for i, bdf in enumerate((*api["PCI"], api["USB_BDF"]), 31):
                group = pci / str(i)
                group.mkdir()
                (pci / bdf / "vfio-dev" / f"vfio{i}").mkdir(parents=True)
                (pci / bdf / "iommu_group").symlink_to(group)
                groups.add(f"/dev/vfio/{i}")
                chars.add(f"/dev/vfio/devices/vfio{i}")
            expected = api["guest_pci"](True)
            verify(groups, expected, pci=pci)
            verify(chars, expected, pci=pci)
            verify(groups - {"/dev/vfio/33"}, api["PCI"], pci=pci)
            for fds in (
                groups - {"/dev/vfio/33"},
                groups | {"/dev/vfio/15"},
                groups | {"/dev/bus/usb/003/004"},
                (chars - {"/dev/vfio/devices/vfio33"}) | {"/dev/vfio/devices/vfio15"},
            ):
                with self.assertRaisesRegex(Refused, "FDs"):
                    verify(fds, expected, pci=pci)

    def test_get_only_returns_gpu_and_accepts_exact_legacy_session(self):
        import contextlib

        events = []
        marker = {
            "uuid": "fixture",
            "split_pci": True,
            "bridge_pm": {},
            "windows_control": True,
        }

        def read_only(action, *args, readonly=False):
            self.assertEqual(action, "dumpxml")
            self.assertTrue(readonly)
            return USB_XML if "--inactive" in args else active

        self.env.update(
            virsh=read_only,
            vm_state=lambda: "running",
            drivers=lambda: dict.fromkeys(api["PCI"], "vfio-pci"),
            assert_bridge_power_held=lambda _: None,
            verify_usb_controller=lambda *, vfio: self.assertTrue(vfio),
            windows_control_connection=contextlib.nullcontext,
            control_reply=lambda _, action, ident: events.append(action),
            wait_for=lambda *a: None,
            console_stop=lambda: None,
            finish_split_pci_return=lambda *a, **k: events.append("GPU"),
            change_pci_binding=self.fail,
        )
        for mode in ("gpu-only", "reserved", "legacy"):
            with self.subTest(mode=mode):
                self.env["boot_usb_reserved"] = lambda mode=mode: mode != "gpu-only"
                active = api["candidate"](USB_XML, split=True, windows_control=True)
                self.gate.write_text(json.dumps(marker))
                if mode == "legacy":
                    doc = ET.fromstring(active)
                    doc.findall("devices/hostdev")[-1].set("managed", "yes")
                    active = ET.tostring(doc)
                    self.env["boot_usb_reserved"] = lambda: False
                    with self.assertRaises(Refused):
                        api["get_gpu"]()
                    self.assertEqual(events, [])
                    self.gate.write_text(json.dumps(marker | {"windows_usb": True}))
                api["get_gpu"]()
                self.assertEqual(events, ["prepare", "shutdown", "GPU", "GPU"])
                events.clear()
                (self.root / "windows-shutdown-submitted").unlink()

    def test_windows_control_adds_only_a_private_serial_channel(self):
        build = api["candidate"]
        doc = ET.fromstring(build(XML, split=True, windows_control=True))
        channels = doc.findall("devices/channel")
        self.assertEqual(len(channels), 1)
        self.assertEqual(
            channels[0].find("target").attrib,
            {"type": "virtio", "name": api["CONTROL_NAME"]},
        )
        self.assertEqual(
            channels[0].find("source").get("path"), str(api["CONTROL_SOCKET"])
        )
        doc.find("devices").remove(channels[0])
        self.assertEqual(ET.tostring(doc), build(XML, split=True))
        with self.assertRaises(Refused):
            build(XML, windows_control=True)

    def test_windows_vendor_trial_changes_only_temporary_hyperv_vendor(self):
        base = XML.replace(
            "<devices>",
            '<features><hyperv mode="custom"><relaxed state="on"/></hyperv></features><devices>',
        )
        build = api["candidate"]
        doc = ET.fromstring(
            build(base, split=True, windows_control=True, hyperv_vendor_trial=True)
        )
        hv = doc.find("features/hyperv")
        self.assertEqual(
            hv.find("vendor_id").attrib, {"state": "on", "value": "AuthenticAMD"}
        )
        hv.remove(hv.find("vendor_id"))
        self.assertEqual(
            ET.tostring(doc), build(base, split=True, windows_control=True)
        )
        with self.assertRaises(Refused):
            build(base, split=True, hyperv_vendor_trial=True)

    def test_drop_reclaims_idle_model_then_checks_worker_is_gone(self):
        reclaim = api["reclaim_idle_models"]
        for model in sorted(api["MODELS"]):
            with self.subTest(model=model):
                self.check_reclaim(reclaim, model)

    def check_reclaim(self, reclaim, model):

        def snap(worker, state):
            return {
                "chat": {
                    "worker": worker,
                    "models": dict.fromkeys(api["MODELS"], "unloaded") | {model: state},
                }
            }

        calls = []

        def unload(action, name):
            calls.append((action, name))
            return {"success": True}

        for before, after, expected in (
            (snap("idle", "loaded"), snap("unloaded", "unloaded"), None),
            (snap("idle", "loaded"), snap("idle", "loaded"), "unload not verified"),
            (snap("busy", "loaded"), None, "busy or transitioning"),
            (snap("transition", "loading"), None, "busy or transitioning"),
            (snap("unloaded", "unloaded"), None, None),
        ):
            calls.clear()
            readings = iter((before, after))
            with patch.dict(
                reclaim.__globals__,
                {
                    "status": lambda readings=readings: next(readings),
                    "check_model_locks": lambda _: None,
                    "invoke_client": unload,
                },
            ):
                if expected:
                    with self.assertRaisesRegex(Refused, expected):
                        reclaim()
                else:
                    reclaim()
            self.assertEqual(calls, [("unload", model)] if after else [])

    def test_performance_profile_is_temporary_and_reserves_first_physical_core(self):
        base = XML.replace(
            "<devices>",
            '<memory unit="KiB">16777216</memory><currentMemory unit="KiB">16777216</currentMemory><vcpu placement="static">12</vcpu><cpu mode="host-passthrough"><topology sockets="1" cores="6" threads="2"/></cpu><devices>',
        )
        build = api["candidate"]
        doc = ET.fromstring(
            build(base, split=True, windows_control=True, performance=True)
        )
        api["verify_performance_xml"](doc)
        self.assertEqual(doc.findtext("memory"), str(53 * 1024 * 1024))
        self.assertEqual(
            doc.find("cpu/topology").attrib,
            {"sockets": "1", "cores": "7", "threads": "2"},
        )
        self.assertEqual(
            [int(x.get("cpuset")) for x in doc.findall("cputune/vcpupin")],
            [1, 9, 2, 10, 3, 11, 4, 12, 5, 13, 6, 14, 7, 15],
        )
        self.assertEqual(ET.fromstring(build(base)).findtext("memory"), "16777216")
        self.assertIsNone(ET.fromstring(build(base)).find("cputune"))
        with self.assertRaises(Refused):
            build(base, performance=True)

    def test_arc_requires_actual_reclaim_and_restores_effective_auto_limit(self):
        fn = api["restore_arc"]
        gib = api["GIB"]
        old = 61 * gib
        writes = []
        state = {
            "c_min": 2 * gib,
            "c_max": old,
            "size": 40 * gib,
            "available": 20 * gib,
            "configured": 0,
        }

        class Limit:
            def read_text(self):
                return str(state["configured"])

            def write_text(self, text):
                value = int(text)
                writes.append(value)
                state["configured"] = value
                if value:
                    state["c_max"] = (
                        value  # Runtime zero does not reset the effective cap.
                    )

        def reclaim(probe, _timeout, _message):
            self.assertFalse(probe())
            state.update(size=3 * gib, available=57 * gib)
            self.assertTrue(probe())

        with patch.dict(
            fn.__globals__,
            {
                "ARC_LIMIT": Limit(),
                "read_arc": lambda: state,
                "mem_available": lambda: state["available"],
                "wait_for": reclaim,
                "assert_guest_stopped": lambda: None,
            },
        ):
            plan = api["plan_arc"]()
            api["apply_arc_budget"](plan)
            self.assertTrue(api["arc_budget_ready"](plan))
            fn(plan)
            self.assertEqual(state["c_max"], old)
            self.assertEqual(state["configured"], 0)
        self.assertEqual(writes, [3 * gib, old, 0])

    def test_arc_assistance_rechecks_until_operator_frees_enough_memory(self):
        fn = api["apply_arc_budget"]
        gib = api["GIB"]
        state = {"available": 22 * gib}
        answers = iter((50 * gib, 57 * gib))
        calls = []

        def prompt():
            calls.append(state["available"] // gib)
            state["available"] = next(answers)

        def timeout(*_):
            raise Refused("deadline")

        from types import SimpleNamespace

        with patch.dict(
            fn.__globals__,
            {
                "ARC_LIMIT": SimpleNamespace(read_text=lambda: str(3 * gib)),
                "read_arc": lambda: {"size": 2 * gib, "c_max": 3 * gib},
                "mem_available": lambda: state["available"],
                "wait_for": timeout,
                "prompt_for_memory": prompt,
            },
        ):
            fn({"configured": 3 * gib, "effective": 3 * gib}, assist=True)
        self.assertEqual(calls, [22, 50])

    def test_memory_prompt_eof_and_interrupt_cancel_without_retry(self):
        fn = api["prompt_for_memory"]
        from types import SimpleNamespace

        for interrupt in (EOFError, KeyboardInterrupt):
            with (
                patch.dict(
                    fn.__globals__,
                    {
                        "largest_user_processes": lambda _: [],
                        "pwd": SimpleNamespace(
                            getpwnam=lambda _: SimpleNamespace(pw_uid=1000)
                        ),
                    },
                ),
                patch("sys.stdin.isatty", return_value=True),
                patch("builtins.input", side_effect=interrupt) as key,
                self.assertRaisesRegex(Refused, "memory recovery cancelled"),
            ):
                fn()
            key.assert_called_once()

    def test_arc_restore_refuses_changed_policy_and_active_guest(self):
        fn = api["restore_arc"]
        gib = api["GIB"]
        plan = {"configured": 0, "effective": 61 * gib}
        with (
            patch.dict(fn.__globals__, {"assert_guest_stopped": self.fail}),
            self.assertRaises(AssertionError),
        ):
            fn(plan)
        from types import SimpleNamespace

        with (
            patch.dict(
                fn.__globals__,
                {
                    "assert_guest_stopped": lambda: None,
                    "ARC_LIMIT": SimpleNamespace(
                        read_text=lambda: str(9 * gib), write_text=self.fail
                    ),
                    "read_arc": lambda: {"c_max": 9 * gib},
                },
            ),
            self.assertRaisesRegex(Refused, "ARC policy changed"),
        ):
            fn(plan)

    def control_socket(self, *states):
        import stat
        import struct
        from types import SimpleNamespace

        peer = Mock()
        peer.__enter__ = Mock(return_value=peer)
        peer.__exit__ = Mock(return_value=False)
        peer.getsockopt.return_value = struct.pack("3i", 523, 301, 301)
        transitions = iter(states)
        observed = []

        def channel():
            observed.append(peer.connect.called)
            return "fixture", next(transitions)

        endpoint = Mock()
        endpoint.lstat.return_value = SimpleNamespace(
            st_mode=stat.S_IFSOCK, st_uid=301, st_dev=1, st_ino=2
        )
        self.env.update(
            CONTROL_SOCKET=endpoint,
            vm_state=lambda: "running",
            windows_channel_state=channel,
            pwd=SimpleNamespace(getpwnam=lambda _: SimpleNamespace(pw_uid=301)),
        )
        self.enterContext(patch("socket.socket", return_value=peer))
        self.enterContext(patch("socket.SO_PEERCRED", 17, create=True))
        return peer, observed

    def test_host_socket_stays_open_while_guest_port_connects(self):
        peer, observed = self.control_socket(
            "disconnected", "disconnected", "connected"
        )
        with patch("time.sleep"), api["windows_control_connection"]() as con:
            self.assertIs(con, peer)
        self.assertEqual(observed, [False, True, True])
        peer.connect.assert_called_once()
        peer.sendall.assert_not_called()  # get must work with Sunshine already running

    @staticmethod
    def ack(ident, status):
        data = {"version": 1, "id": ident, "status": status}
        return (json.dumps(data) + "\n").encode()

    def test_boot_port_reset_reprobes_only_ready_then_starts_once(self):
        peer, _ = self.control_socket(
            "disconnected",
            "connected",  # firmware
            "connected",
            "disconnected",  # ExitBootServices
            "connected",  # KekeVPC
            "connected",
        )
        firmware, agent, start = (c * 32 for c in "abc")
        ready = self.ack(agent, "ready")
        peer.recv.side_effect = [
            ready[:5],
            ready[5:],
            self.ack(start, "stream-started"),
        ]
        with (
            patch("secrets.token_hex", side_effect=[firmware, agent, start]),
            patch("select.select", side_effect=[([], [], [])] * 3 + [([peer], [], [])]),
            api["windows_control_connection"](startup=True) as con,
        ):
            api["control_reply"](con, "start")
        peer.connect.assert_called_once()
        sent = [json.loads(c.args[0]) for c in peer.sendall.call_args_list]
        self.assertEqual(
            [(m["action"], m["id"]) for m in sent],
            [("ready", firmware), ("ready", agent), ("start", start)],
        )

    def test_boot_silence_is_not_a_reset_and_flapping_does_not_extend_deadline(self):
        for states, probes in (([True] * 5, 1), ([True, False, True, False, True], 2)):
            peer = Mock()
            with (
                self.subTest(states=states),
                patch("time.monotonic", side_effect=[0, 1, 29, 55, 99, 105]),
                patch("select.select", return_value=([], [], [])),
                self.assertRaisesRegex(Refused, "ready timed out; GPU start not sent"),
            ):
                api["wait_for_windows_agent"](peer, Mock(side_effect=states))
            self.assertEqual(peer.sendall.call_count, probes)
            for c in peer.sendall.call_args_list:
                self.assertEqual(json.loads(c.args[0])["action"], "ready")

    def test_boot_rejects_stale_failed_partial_or_disconnected_ready(self):
        ident = "a" * 32
        for parts in (
            [self.ack("b" * 32, "ready")],
            [self.ack(ident, "failed")],
            [b"{", TimeoutError()],
            [b""],
            [self.ack(ident, "ready")],  # guest port closed after reply
        ):
            peer = Mock()
            peer.recv.side_effect = parts
            with (
                self.subTest(parts=parts),
                patch("secrets.token_hex", return_value=ident),
                patch("select.select", return_value=([peer], [], [])),
                self.assertRaises(Refused),
            ):
                api["wait_for_windows_agent"](peer, Mock(side_effect=[True, False]))
            peer.sendall.assert_called_once()

    def test_boot_checks_same_socket_before_accepting_agent(self):
        peer, _ = self.control_socket("disconnected", "connected", "connected")
        ident = "a" * 32
        peer.recv.return_value = self.ack(ident, "ready")
        stat = self.env["CONTROL_SOCKET"].lstat
        replaced = Mock(st_dev=1, st_ino=99, st_uid=301)
        stat.side_effect = [stat.return_value, stat.return_value, replaced]
        with (
            patch("secrets.token_hex", return_value=ident),
            patch("select.select", return_value=([peer], [], [])),
            self.assertRaisesRegex(Refused, "socket changed"),
            api["windows_control_connection"](startup=True),
        ):
            self.fail("socket replaced before start")
        peer.sendall.assert_called_once()

    def test_control_timeouts_name_the_operation_and_never_replay_it(self):
        for action in ("start", "prepare", "shutdown"):
            peer = Mock()
            peer.recv.side_effect = TimeoutError
            with (
                self.subTest(action=action),
                self.assertRaisesRegex(Refused, f"{action} reply timed out"),
            ):
                api["control_reply"](peer, action)
            peer.sendall.assert_called_once()

    def test_get_needs_fresh_gpu_disabled_before_shutdown_or_pci_return(self):
        import contextlib

        marker = {"uuid": "fixture", "split_pci": True, "bridge_pm": {}}
        peer = Mock()
        self.env.update(
            vm_state=lambda: "running",
            virsh=lambda *a, **k: XML,
            verify_runtime_xml=Mock(),
            drivers=lambda: dict.fromkeys(api["PCI"], "vfio-pci"),
            assert_bridge_power_held=Mock(),
            windows_control_connection=lambda: contextlib.nullcontext(peer),
            shutdown_guest=self.fail,
            console_stop=self.fail,
            finish_split_pci_return=self.fail,
        )
        self.gate.write_text(json.dumps(marker))
        with self.assertRaisesRegex(Refused, "refusing ACPI"):
            api["get_gpu"]()
        peer.sendall.assert_not_called()
        self.gate.write_text(json.dumps(marker | {"windows_control": True}))
        submitted = self.root / "windows-shutdown-submitted"
        ident = "a" * 32
        self.enterContext(patch("secrets.token_hex", return_value=ident))
        for failure in (
            self.ack(ident, "failed"),
            self.ack("b" * 32, "gpu-disabled"),
            b"",
            TimeoutError(),
        ):
            peer.reset_mock()
            peer.recv.side_effect = [failure]
            with self.subTest(failure=failure), self.assertRaises(Refused):
                api["get_gpu"]()
            peer.sendall.assert_called_once()
            self.assertEqual(
                json.loads(peer.sendall.call_args.args[0])["action"], "prepare"
            )
            self.assertFalse(submitted.exists())
            self.assertTrue(self.gate.exists())
        peer.reset_mock()
        peer.recv.side_effect = [self.ack(ident, "gpu-disabled"), TimeoutError()]
        with self.assertRaisesRegex(Refused, "shutdown reply timed out"):
            api["get_gpu"]()
        self.assertEqual(submitted.read_text(), ident)
        with self.assertRaisesRegex(Refused, "already submitted"):
            api["get_gpu"]()
        sent = [json.loads(c.args[0]) for c in peer.sendall.call_args_list]
        self.assertEqual(
            [(m["action"], m["id"]) for m in sent],
            [("prepare", ident), ("shutdown", ident)],
        )
        self.assertTrue(self.gate.exists())

    def test_windows_control_requires_matching_positive_ack(self):
        go = api["control_reply"]
        ident = "a" * 32

        peer = Mock()
        reply = self.ack(ident, "gpu-disabled")
        peer.recv.return_value = reply
        go(peer, "prepare", ident)
        self.assertEqual(
            json.loads(peer.sendall.call_args.args[0]),
            {"version": 1, "id": ident, "action": "prepare"},
        )
        for frame in (reply + reply, b"x" * 2048, self.ack(ident, "ready")):
            peer.recv.return_value = frame
            with self.assertRaises(Refused):
                go(peer, "prepare", ident)

    def test_unexpected_console_or_device_refused(self):
        for alt in (
            XML.replace("<devices>", '<devices><hostdev type="usb"/>'),
            XML.replace('type="vga"', 'type="none"'),
            XML.replace(
                "</devices>",
                '<video><address type="pci" bus="0x7" slot="0" function="0"/></video></devices>',
            ),
            XML.replace("/dev/zvol/pcpool/vm/windows", "/dev/nvme0n1"),
        ):
            with self.assertRaises(Refused):
                api["candidate"](alt)

    def test_quit_uses_compositor_not_unlock_or_signal(self):
        import stat
        from types import SimpleNamespace

        fn = api["quit_niri"]
        events = []

        def run(*args, **kwargs):
            events.append((args, kwargs))

        sock = SimpleNamespace(
            lstat=lambda: SimpleNamespace(st_mode=stat.S_IFSOCK),
            stat=lambda: SimpleNamespace(st_uid=1000),
        )
        fakes = {
            "seat": lambda: "2",
            "prop": lambda *a, **k: "2600" if len(a) > 1 else "inactive",
            "lock_gone": lambda: True,
            "string": lambda *a: (
                "Name=keke\nRemote=no\nService=greetd\nType=wayland\nActive=yes"
            ),
            "RUNTIME": SimpleNamespace(glob=lambda pattern: [sock]),
            "run": run,
            "wait_for": lambda *a: None,
            "ctl": lambda *a: events.append((a, {})),
        }
        with patch.dict(fn.__globals__, fakes):
            fn()
        self.assertEqual(events[0][0], ("niri", "msg", "action", "quit", "-s"))
        self.assertTrue(events[0][1]["user"])
        self.assertEqual(events[1][0], ("stop", "greetd.service"))

    def test_gated_greetd_fallback_is_stopped_only_after_lock_and_niri_exit(self):
        fn = api["finish_graphical_exit"]
        with TemporaryDirectory() as directory:
            gate = Path(directory) / "gate"
            gate.touch()
            sessions = ["3"]
            commands = []

            def stop(*args):
                commands.append(args)
                sessions[0] = ""

            fakes = {
                "GATE": gate,
                "seat": lambda: sessions[0],
                "lock_gone": lambda: True,
                "prop": lambda *a, **k: "inactive",
                "ctl": stop,
                "wait_for": lambda predicate, timeout, message: self.assertTrue(
                    predicate(), message
                ),
                "string": lambda *a: (
                    "Name=keke\nSeat=seat0\nTTY=tty1\nRemote=no\nService=greetd\nType=wayland\nClass=user\nActive=yes"
                ),
            }
            with (
                patch.dict(fn.__globals__, fakes),
                self.assertRaisesRegex(Refused, "unexpected graphical session"),
            ):
                fn("2")
            self.assertEqual(commands, [])
            fakes["string"] = lambda *a: (
                "Name=keke\nSeat=seat0\nTTY=tty1\nRemote=no\nService=greetd\nType=wayland\nClass=greeter\nActive=yes\nScope=session-3.scope"
            )
            with patch.dict(fn.__globals__, fakes):
                fn("2")
            self.assertEqual(commands, [("stop", "greetd.service")])

    def test_only_the_already_verified_closing_tty_seat_can_linger(self):
        fn = api["finish_graphical_exit"]

        def check(remaining, kind, state, expected):
            seats = iter(["65", remaining])
            details = {
                "Name": "keke",
                "Seat": "seat0",
                "TTY": "tty1",
                "Remote": "no",
                "Service": "greetd",
                "Type": kind,
                "State": state,
                "Class": "greeter",
                "Scope": f"session-{remaining}.scope",
            }
            fakes = {
                "seat": lambda: next(seats),
                "lock_gone": lambda: True,
                "prop": lambda *a, **k: "inactive",
                "ctl": lambda *a: None,
                "greetd_seat_details": lambda _: details,
                "wait_for": lambda probe, timeout, message: self.assertEqual(
                    probe(), expected, message
                ),
            }
            with patch.dict(fn.__globals__, fakes):
                fn("65")

        check("65", "tty", "closing", True)
        check("65", "wayland", "closing", False)
        check("65", "tty", "active", False)
        check("66", "tty", "closing", False)

    def test_bridge_power_is_scoped_to_the_exclusive_gpu_board(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            pci = root / "devices"
            pci.mkdir()
            parent = root
            addresses = [*api["GPU_BRIDGES"], *api["PCI"]]
            for index, a in enumerate(addresses):
                node = parent / a
                node.mkdir()
                (pci / a).symlink_to(node)
                if index < 2:
                    (node / "vendor").write_text("0x1002\n")
                    (node / "device").write_text(api["GPU_BRIDGES"][a] + "\n")
                    (node / "class").write_text("0x060400\n")
                    (node / "power").mkdir()
                    (node / "power/control").write_text(
                        "auto\n" if index == 0 else "on\n"
                    )
                    parent = node
            locate = api["gpu_bridge_controls"]
            controls = locate(pci)
            plan = api["bridge_power_plan"](controls)
            self.assertEqual(plan, {addresses[0]: "auto", addresses[1]: "on"})
            operation = api["apply_bridge_power"]
            check = api["assert_bridge_power_held"]
            with patch.dict(
                operation.__globals__, {"gpu_bridge_controls": lambda: locate(pci)}
            ):
                with self.assertRaisesRegex(Refused, "power hold lost"):
                    check(plan)
                operation(plan, hold=True)
                check(plan)
                operation(plan, hold=False)
                self.assertEqual(api["bridge_power_plan"](controls), plan)
                (parent / "0000:0c:00.2").mkdir()
                with self.assertRaisesRegex(
                    Refused, "not an exclusive graphics-board bridge"
                ):
                    operation(plan, hold=True)
            self.assertEqual(api["bridge_power_plan"](controls), plan)

    def test_return_timeout_never_sends_a_second_guest_power_request(self):
        fn = api["shutdown_guest"]
        calls = []

        def state():
            raise subprocess.TimeoutExpired("virsh domstate", 12)

        with (
            patch.dict(
                fn.__globals__,
                {"virsh": lambda *args: calls.append(args), "vm_state": state},
            ),
            self.assertRaisesRegex(Refused, "device teardown; return is unconfirmed"),
        ):
            fn("running")
        self.assertEqual(
            calls, [("shutdown", fn.__globals__["GUEST"], "--mode", "acpi")]
        )

    def test_force_drain_uses_verified_niri_without_ipc_and_waits_for_locker(self):
        fn = api["quit_niri"]
        endpoint = ("2", "2600", "/fixture")
        events = []
        with patch.dict(
            fn.__globals__,
            {
                "niri_endpoint": lambda: endpoint,
                "run": self.fail,
                "terminate_verified_niri": lambda target: events.append(
                    ("term", target)
                ),
                "wait_for": lambda probe, timeout, message: events.append(message),
                "finish_graphical_exit": lambda seat: events.append(("finish", seat)),
            },
        ):
            fn(endpoint, force=True)
        self.assertEqual(
            events,
            [
                ("term", endpoint),
                "compositor did not exit",
                "locker still present; leaving it alone",
                ("finish", "2"),
            ],
        )

    def test_never_stops_greetd_when_locker_remains(self):
        import stat
        from types import SimpleNamespace

        fn = api["quit_niri"]
        sock = SimpleNamespace(
            lstat=lambda: SimpleNamespace(st_mode=stat.S_IFSOCK),
            stat=lambda: SimpleNamespace(st_uid=1000),
        )
        calls = []

        def wait_for(_probe, _timeout, message):
            if message.startswith("locker"):
                raise Refused(message)

        with (
            patch.dict(
                fn.__globals__,
                {
                    "seat": lambda: "2",
                    "string": lambda *a: (
                        "Name=keke\nRemote=no\nService=greetd\nType=wayland\nActive=yes"
                    ),
                    "prop": lambda *a, **k: "2600",
                    "RUNTIME": SimpleNamespace(glob=lambda _: [sock]),
                    "run": lambda *a, **k: calls.append(a),
                    "ctl": lambda *a: calls.append(a),
                    "wait_for": wait_for,
                },
            ),
            self.assertRaisesRegex(Refused, "locker still present"),
        ):
            fn()
        self.assertEqual(calls, [("niri", "msg", "action", "quit", "-s")])

    def test_niri_preflight_refuses_timeout_without_issuing_quit(self):
        fn = api["probe_niri"]
        calls = []

        def run(*args, **kwargs):
            calls.append(args)
            raise subprocess.TimeoutExpired(args, 4)

        with (
            patch.dict(
                fn.__globals__,
                {"niri_endpoint": lambda: ("2", "2600", "/fake"), "run": run},
            ),
            self.assertRaisesRegex(Refused, "no handoff started"),
        ):
            fn()
        self.assertEqual(calls, [("niri", "msg", "--json", "version")])

    def test_audio_stops_socket_activation_before_services(self):
        fn = api["drain_audio"]
        calls = []
        with patch.dict(
            fn.__globals__,
            {
                "ctl": lambda *args, **kwargs: calls.append((args, kwargs)),
                "prop": lambda *args, **kwargs: "inactive",
            },
        ):
            fn()
        self.assertEqual(
            calls,
            [
                (("stop", "pipewire.socket", "pipewire-pulse.socket"), {"user": True}),
                (
                    (
                        "stop",
                        "pipewire.service",
                        "pipewire-pulse.service",
                        "wireplumber.service",
                    ),
                    {"user": True},
                ),
            ],
        )

    def test_vga_start_uses_the_persistent_vga_definition(self):
        fn = api["start_vga"]
        events = []
        with (
            TemporaryDirectory() as directory,
            patch.dict(
                fn.__globals__,
                {
                    "GATE": Path(directory) / "absent",
                    "is_native": lambda: True,
                    "vm_state": lambda: "shut off",
                    "assert_guest_boot_policy": lambda: None,
                    "virsh": lambda *a, **k: events.append(a) or XML,
                    "console_available": lambda: events.append("check console"),
                    "console_start": lambda: events.append("start console"),
                },
            ),
        ):
            fn()
        self.assertEqual(
            events,
            [
                ("dumpxml", "--inactive", "pc-win"),
                "check console",
                ("start", "pc-win"),
                "start console",
            ],
        )

    def test_vga_stop_waits_for_shutdown_before_closing_console(self):
        fn = api["stop_vga"]
        events = []
        with (
            TemporaryDirectory() as directory,
            patch.dict(
                fn.__globals__,
                {
                    "GATE": Path(directory) / "absent",
                    "is_native": lambda: True,
                    "vm_state": lambda: "running",
                    "virsh": lambda *a, **k: XML,
                    "shutdown_guest": lambda state: events.append(state),
                    "console_stop": lambda: events.append("close console"),
                },
            ),
        ):
            fn()
        self.assertEqual(events, ["running", "close console"])

    def test_console_mapping_excludes_funnel_and_other_upstreams(self):
        fn = api["console_mapping"]
        host = api["CONSOLE_HOST"]
        cfg = {
            "TCP": {"8443": {"HTTPS": True}},
            "Web": {host: {"Handlers": {"/": {"Proxy": api["CONSOLE_PROXY"]}}}},
        }
        self.assertTrue(fn(cfg))
        cfg["AllowFunnel"] = {host: True}
        self.assertFalse(fn(cfg))
        cfg.pop("AllowFunnel")
        cfg["Web"][host]["Handlers"]["/"]["Proxy"] = "http://127.0.0.1:9931"
        self.assertFalse(fn(cfg))

    def test_return_does_not_read_connector_state_or_touch_edid(self):
        fn = api["restore_linux"]
        commands = []
        with TemporaryDirectory() as directory:
            gate = Path(directory) / "gate"
            gate.touch()
            with patch.dict(
                fn.__globals__,
                {
                    "GATE": gate,
                    "vm_state": lambda: "shut off",
                    "is_native": lambda: True,
                    "lock_gone": lambda: True,
                    "prop": lambda *a, **k: "inactive",
                    "drain_audio": lambda: None,
                    "no_gpu_users": lambda: None,
                    "connectors": lambda: [Path(directory) / "disconnected"],
                    "run": lambda *a, **k: commands.append(a),
                    "ctl": lambda *a, **k: None,
                    "invoke_client": lambda *a: {"gpu_handoff_blocked": False},
                },
            ):
                fn()
            self.assertFalse(gate.exists())
        self.assertEqual(commands, [])

    def test_force_refuses_uninterruptible_compositor_before_attach(self):
        check = api["assert_desktop_kernel_progress"]
        with TemporaryDirectory() as directory:
            proc = Path(directory)
            thread = proc / "42/task/87"
            thread.mkdir(parents=True)
            (thread / "stat").write_text("87 (niri thread (render)) S 0 0")
            self.assertFalse(check("42", proc=proc))
            (thread / "stat").write_text("87 (niri thread (render)) T 0 0")
            self.assertTrue(check("42", proc=proc))
            (thread / "stat").write_text("87 (niri thread (render)) D 0 0")
            with self.assertRaisesRegex(Refused, "no forced detach submitted"):
                check("42", proc=proc)
            with self.assertRaisesRegex(Refused, "compositor changed"):
                check("43", proc=proc)

    def test_both_attach_paths_record_intent_before_dispatch_and_refuse_repeat(self):
        fn = api["submit_attach"]
        for mode in ("normal", "force"):
            with self.subTest(mode=mode), TemporaryDirectory() as directory:
                gate = Path(directory) / "gate"
                receipt = gate.with_name("force-submitted")
                calls = []

                def timeout(*args, receipt=receipt, mode=mode, calls=calls, **kwargs):
                    self.assertEqual(
                        receipt.read_text(), f"unverified {mode} libvirt submission\n"
                    )
                    calls.append(args)
                    raise subprocess.TimeoutExpired("virsh", 1)

                with patch.dict(fn.__globals__, {"GATE": gate, "virsh": timeout}):
                    with self.assertRaisesRegex(Refused, "do not retry"):
                        fn(23, mode=mode, timeout=1)
                    with self.assertRaises(FileExistsError):
                        fn(23, mode=mode, timeout=1)
                self.assertEqual(len(calls), 1)

    def test_unverified_force_receipt_fences_force_and_get(self):
        with TemporaryDirectory() as directory:
            gate = Path(directory) / "gate"
            gate.touch()
            (gate.parent / "force-submitted").touch()
            for action in ("force_drop", "get_gpu"):
                fn = api[action]
                with (
                    patch.dict(fn.__globals__, {"GATE": gate}),
                    self.assertRaisesRegex(Refused, "submission"),
                ):
                    fn()
            self.assertTrue(gate.exists())

    def test_split_park_verifies_no_users_and_does_not_reattach(self):
        fn = api["finish_split_pci_return"]
        calls = []
        with patch.dict(
            fn.__globals__,
            {
                "assert_bridge_power_held": lambda p: calls.append("pm"),
                "assert_d3cold_blocked": lambda: calls.append("d3cold"),
                "no_gpu_users": lambda: calls.append("no users"),
                "verify_gpu_config": lambda: calls.append("config"),
                "drivers": lambda: dict.fromkeys(api["PCI"], "vfio-pci"),
                "change_pci_binding": self.fail,
                "restore_linux": self.fail,
            },
        ):
            fn({}, d3cold={}, park=True)
        self.assertEqual(calls, ["pm", "d3cold", "no users", "config"])

    def test_live_config_rejects_all_ones_short_or_wrong_identity(self):
        fn = api["verify_gpu_config"]
        with TemporaryDirectory() as directory:
            pci = Path(directory)
            gpu, audio = api["PCI"]
            for a in (gpu, audio):
                (pci / a).mkdir()
            (pci / audio / "config").write_bytes(bytes.fromhex("021030ab"))
            gpu_config = pci / gpu / "config"
            for invalid in ("ffffffff", "", "02107e", "021030ab"):
                gpu_config.write_bytes(bytes.fromhex(invalid))
                with self.assertRaisesRegex(Refused, "refusing next stage"):
                    fn(pci)
            gpu_config.write_bytes(bytes.fromhex("02107e74"))
            fn(pci)

    def test_native_probe_rejects_inaccessible_or_unknown_gpu_power(self):
        fn = api["require_gpu_d0"]
        with TemporaryDirectory() as directory:
            pci = Path(directory)
            node = pci / next(iter(api["PCI"]))
            node.mkdir()
            state = node / "power_state"
            for mode in ("D3cold", "D3hot", "unknown"):
                state.write_text(mode)
                with self.assertRaisesRegex(Refused, "no native probe submitted"):
                    fn(pci)
            state.write_text("D0")
            fn(pci)

    def test_unprobe_only_unbinds_the_expected_gpu_and_records_identity(self):
        fn = api["unprobe_vfio_gpu"]
        gpu, audio = api["PCI"]
        with TemporaryDirectory() as directory:
            root = Path(directory)
            gate = root / "gate"
            gate.write_text('{"uuid":"expected"}')
            pci = root / "pci"
            node = pci / gpu
            node.mkdir(parents=True)
            vfio = root / "vfio-pci"
            vfio.mkdir()
            (node / "driver").symlink_to(vfio)
            override = node / "driver_override"
            override.write_text("vfio-pci\n")
            states = iter(
                ({gpu: "vfio-pci", audio: "vfio-pci"}, {gpu: None, audio: "vfio-pci"})
            )
            with patch.dict(
                fn.__globals__,
                {
                    "GATE": gate,
                    "assert_guest_stopped": lambda: None,
                    "drivers": lambda: next(states),
                },
            ):
                fn(pci=pci, vfio=vfio)
                self.assertTrue(api["unbound_gpu_verified"]())
            self.assertEqual((vfio / "unbind").read_text(), gpu + "\n")
            self.assertEqual(override.read_text(), "vfio-pci\n")
            self.assertFalse((root / "force-submitted").exists())

    def test_split_reattach_timeout_keeps_receipt_and_does_not_retry(self):
        fn = api["change_pci_binding"]
        address = "0000:0c:00.0"
        with TemporaryDirectory() as directory:
            gate = Path(directory) / "gate"
            gate.touch()
            receipt = gate.with_name("force-submitted")
            calls = []

            def rpc(*args, **kwargs):
                if args[0] == "list":
                    return b""
                self.assertEqual(
                    receipt.read_text(), f"unverified nodedev-reattach {address}\n"
                )
                calls.append(args)
                raise subprocess.TimeoutExpired("virsh", 35)

            with patch.dict(
                fn.__globals__,
                {
                    "GATE": gate,
                    "vm_state": lambda: "shut off",
                    "virsh": rpc,
                    "drivers": lambda: {address: "vfio-pci"},
                },
            ):
                with self.assertRaisesRegex(Refused, "no further PCI changes"):
                    fn(address, detach=False)
                with self.assertRaises(FileExistsError):
                    fn(address, detach=False)
                with self.assertRaisesRegex(Refused, "standalone PCI change"):
                    api["recover_force_receipt"]()
            self.assertEqual(calls, [("nodedev-reattach", "pci_0000_0c_00_0")])

    def test_get_force_does_not_treat_shut_off_as_a_resolved_submission(self):
        fn = api["get_gpu"]
        with TemporaryDirectory() as directory:
            gate = Path(directory) / "gate"
            gate.touch()
            receipt = gate.with_name("force-submitted")
            receipt.write_text("unverified normal libvirt submission\n")
            with (
                patch.dict(
                    fn.__globals__, {"GATE": gate, "vm_state": lambda: "shut off"}
                ),
                self.assertRaisesRegex(Refused, "no proven running guest"),
            ):
                fn(force=True)
            self.assertTrue(receipt.exists())

    def test_verified_get_force_receipt_needs_running_guest_and_original_uuid(self):
        fn = api["recover_force_receipt"]
        with TemporaryDirectory() as directory:
            gate = Path(directory) / "gate"
            gate.write_text('{"uuid":"fixture"}')
            receipt = gate.with_name("force-submitted")
            receipt.write_text("unverified force libvirt submission\n")
            audits = []
            with patch.dict(
                fn.__globals__,
                {
                    "GATE": gate,
                    "vm_state": lambda: "running",
                    "virsh": lambda *a, **k: XML,
                    "verify_running": lambda *a, **k: audits.append(k),
                },
            ):
                fn()
            self.assertEqual(audits, [{"expected_state": "running", "split": False}])
            self.assertFalse(receipt.exists())

    def test_get_never_resumes_or_forces_paused_guest(self):
        fn = api["get_gpu"]
        with TemporaryDirectory() as directory:
            gate = Path(directory) / "gate"
            gate.write_text('{"uuid":"fixture", "remote":false}')
            with (
                patch.dict(
                    fn.__globals__,
                    {
                        "GATE": gate,
                        "vm_state": lambda: "paused",
                        "virsh": lambda *a, **k: XML,
                    },
                ),
                self.assertRaisesRegex(Refused, "paused"),
            ):
                fn()
            self.assertTrue(gate.exists())


if __name__ == "__main__":
    unittest.main()

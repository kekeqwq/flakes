"""PC-only GPU handoff. libvirt manages PCI detach/reattach; never unlock a session."""

import argparse
import contextlib
import fcntl
import http.client
import json
import os
import pwd
import re
import secrets
import select
import signal
import socket
import stat
import struct
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from pathlib import Path

BIN = Path("/run/current-system/sw/bin")
GATE = Path("@gate@")
STATUS = Path("@status@")
CATALOG = Path(__file__).parent / "../../System/Common/pi-pc-models.json"
MODELS = frozenset(json.loads(CATALOG.read_text()).values())
SPLIT_PCI = {"yes": True}.get("@splitPci@", False)
WINDOWS_CONTROL = {"yes": True}.get("@windowsControl@", False)
WINDOWS_HYPERV_VENDOR_TRIAL = {"yes": True}.get("@windowsHypervVendorTrial@", False)
WINDOWS_PERFORMANCE = {"yes": True}.get("@windowsPerformance@", False)
GIB = 1024**3
WINDOWS_MEMORY_GIB = 53
WINDOWS_ARC_LIMIT = 3 * GIB
WINDOWS_MIN_AVAILABLE = (WINDOWS_MEMORY_GIB + 4) * GIB
WINDOWS_CPUS = tuple(cpu for core in range(1, 8) for cpu in (core, core + 8))
ARC_LIMIT = Path("/sys/module/zfs/parameters/zfs_arc_max")
ARC_STATS = Path("/proc/spl/kstat/zfs/arcstats")
MEMINFO = Path("/proc/meminfo")
CONTROL_NAME = "org.keke.vpc.control.1"
CONTROL_SOCKET = Path("/run/pc-win-control/control.sock")
RUNTIME = Path("/run/user/1000")
GUEST = "pc-win"
CONSOLE_HOST = "@consoleHost@"
CONSOLE_PROXY = "unix:/run/pc-win-web/web.sock"
CONSOLE_UNITS = ("pc-win-console-tailnet.service", "pc-win-console-web.service")
PCI = {
    "0000:0c:00.0": ("amdgpu", "0x747e"),
    "0000:0c:00.1": ("snd_hda_intel", "0xab30"),
}
GPU_BRIDGES = {"0000:0a:00.0": "0x1478", "0000:0b:00.0": "0x1479"}
# Deliberately outside PCI: GPU power, reset and native return never cover USB.
USB_BDF = "0000:0e:00.3"
LINUX_USB_BDF = "0000:02:00.0"
USB_BOOT = Path("/run/pc-windows-usb")
AUDIO = [
    "pipewire.socket",
    "pipewire-pulse.socket",
    "pipewire.service",
    "pipewire-pulse.service",
    "wireplumber.service",
]


class Refused(Exception):
    pass


def require(condition, why):
    if not condition:
        raise Refused(why)


def run(command, *args, user=False, timeout=8, env=None, data=None):
    exe = Path(command) if str(command).startswith("/") else BIN / command
    extra = {}
    base = {"LC_ALL": "C", "PATH": str(BIN)}
    if user:
        account = pwd.getpwnam("keke")
        require(account.pw_uid == 1000, "unexpected desktop UID")
        extra = {"user": account.pw_uid, "group": account.pw_gid, "extra_groups": []}
        base.update(
            HOME=account.pw_dir,
            XDG_RUNTIME_DIR=str(RUNTIME),
            DBUS_SESSION_BUS_ADDRESS=f"unix:path={RUNTIME}/bus",
        )
    result = subprocess.run(
        [exe, *args],
        input=data,
        capture_output=True,
        check=False,
        cwd="/",
        env=base | (env or {}),
        timeout=timeout,
        **extra,
    )
    require(
        result.returncode == 0,
        f"{exe.name} {args[0] if args else ''} exit {result.returncode}",
    )
    return result.stdout


def string(*a, **kw):
    return run(*a, **kw).decode().strip()


def ctl(*args, user=False, timeout=20):
    return string(
        "systemctl", "--user" if user else "--system", *args, user=user, timeout=timeout
    )


def prop(unit, key="ActiveState", user=False):
    return ctl("show", unit, "-p", key, "--value", user=user)


def virsh(*args, readonly=False, timeout=12):
    return run(
        "virsh",
        *(["-r"] if readonly else []),
        "-c",
        "qemu:///system",
        *args,
        timeout=timeout,
    )


def wait_for(probe, timeout, message):
    end = time.monotonic() + timeout
    while not probe():
        require(time.monotonic() < end, message)
        time.sleep(0.3)


def drivers():
    current = {}
    for address in PCI:
        p = Path("/sys/bus/pci/devices") / address
        require(
            (p / "vendor").read_text().strip() == "0x1002"
            and (p / "device").read_text().strip() == PCI[address][1],
            "PCI identity changed",
        )
        require(
            p.resolve(strict=True).parent.name == "0000:0b:00.0", "PCI upstream changed"
        )
        require(
            {q.name for q in (p / "iommu_group/devices").iterdir()} == {address},
            "IOMMU group is not exclusive",
        )
        require(
            {q.name for q in p.resolve().parent.glob("????:??:??.?")} == set(PCI),
            "PCI bus is not exclusive",
        )
        current[address] = (
            (p / "driver").resolve().name if (p / "driver").is_symlink() else None
        )
    return current


def is_native():
    return drivers() == {a: v[0] for a, v in PCI.items()}


def verify_usb_controller(*, vfio=False, pci=Path("/sys/bus/pci/devices")):
    # Only the PCI function is selected; its downstream devices are unrestricted.
    node = (pci / USB_BDF).resolve(strict=True)
    bridge = node.parent
    require(
        node.name == USB_BDF
        and bridge.name == "0000:00:08.1"
        and (bridge / "vendor").read_text().strip() == "0x1022"
        and (bridge / "device").read_text().strip() == "0x1484"
        and all(
            (node / key).read_text().strip() == value
            for key, value in {
                "vendor": "0x1022",
                "device": "0x149c",
                "subsystem_vendor": "0x1043",
                "subsystem_device": "0x87c0",
                "class": "0x0c0330",
                "reset_method": "pm",
            }.items()
        ),
        "unexpected PC USB controller or reset scope",
    )
    require(
        {p.name for p in (node / "iommu_group/devices").iterdir()} == {USB_BDF},
        "USB controller is not isolated",
    )
    # This is a shared multifunction endpoint, NOT an exclusive GPU bridge.
    # The other functions (including CCP and onboard audio) must stay on Linux.
    siblings = {p for p in bridge.glob("????:??:??.?") if p != node}
    require(
        {p.name for p in siblings} == {f"0000:0e:00.{i}" for i in (0, 1, 4)}
        and all(not (p / "driver").resolve().name.startswith("vfio") for p in siblings),
        "USB sibling topology or ownership changed",
    )
    require(
        (pci / LINUX_USB_BDF / "driver").resolve(strict=True).name == "xhci_hcd",
        "Linux USB controller not available",
    )
    driver = (node / "driver").resolve(strict=True).name
    override = (node / "driver_override").read_text().strip()
    if vfio:
        # Never probe a running guest's PCI configuration space.
        require(driver == override == "vfio-pci", "USB controller not on VFIO")
        return
    require(
        driver == "xhci_hcd" and override in ("", "(null)"),
        "USB controller not on the native driver",
    )
    with (node / "config").open("rb", buffering=0) as cfg:
        require(
            cfg.read(4) == bytes.fromhex("22109c14"), "USB PCI ID unreadable or wrong"
        )
    roots = list(node.glob("usb[0-9]*"))
    require(
        len(roots) == 2
        and {(r / "speed").read_text().strip() for r in roots} == {"480", "10000"}
        and all((r / "maxchild").read_text().strip() == "4" for r in roots),
        "expected four USB 2.0 and four SuperSpeed root paths",
    )


def check_usb_storage(
    controller=Path("/sys/bus/pci/devices") / USB_BDF,
    blocks=Path("/sys/dev/block"),
    mountinfo=Path("/proc/self/mountinfo"),
    swaps=Path("/proc/swaps"),
):
    # No peripheral selection. Refuse to pull storage out from under the host.
    parent = controller.resolve(strict=True)
    busy = {line.split()[2] for line in mountinfo.read_text().splitlines()}
    for line in swaps.read_text().splitlines()[1:]:
        dev = Path(line.split()[0]).stat().st_rdev
        busy.add(f"{os.major(dev)}:{os.minor(dev)}")
    for block in blocks.iterdir():
        if block.resolve(strict=True).is_relative_to(parent):
            require(
                block.name not in busy and not any((block / "holders").iterdir()),
                "USB storage in use; not reserving controller",
            )


def reserve_boot_usb():
    # Private stage-2 unit only, under the same mutex as guest creation. /run
    # lives for one boot, not one generation, daemon, or Windows session.
    require(
        SPLIT_PCI
        and WINDOWS_CONTROL
        and ctl("show", "-p", "SystemState", "--value") == "starting",
        "USB reservation is only allowed during PC startup",
    )
    USB_BOOT.mkdir(mode=0o755)  # Exclusive even if the first attempt failed.
    require(
        all(
            Path(f"/dev/mapper/{name}").is_block_device()
            for name in ("pcroota", "pcrootb")
        )
        and string("findmnt", "-rn", "-o", "SOURCE,FSTYPE", "--mountpoint", "/")
        == "pcpool/root zfs",
        "both LUKS mappings and the imported PC root are required",
    )
    require(
        not GATE.exists() and not force_pending().exists(), "GPU handoff in progress"
    )
    assert_guest_stopped()
    assert_guest_boot_policy()
    base = virsh("dumpxml", "--inactive", GUEST, readonly=True)
    candidate(base)  # Verify the existing private guest before taking any ports.
    verify_usb_slot(ET.fromstring(base).find("devices"))
    run("modprobe", "vfio_pci")
    require(
        Path("/sys/module/vfio_pci/parameters/disable_idle_d3").read_text().strip()
        == "Y",
        "unexpected VFIO power policy",
    )
    verify_usb_controller()
    check_usb_storage()
    pending = USB_BOOT / "submitted"
    pending.touch(mode=0o600, exist_ok=False)
    node = "pci_" + USB_BDF.replace(":", "_").replace(".", "_")
    virsh("nodedev-detach", node, "--driver", "vfio", timeout=25)
    verify_usb_controller(vfio=True)
    pending.rename(USB_BOOT / "ready")
    print(f"Reserved {USB_BDF} for this boot; {LINUX_USB_BDF} stays on Linux.")


def boot_usb_reserved():
    try:
        st = (USB_BOOT / "ready").lstat()
    except FileNotFoundError:
        return False
    require(
        st.st_uid == 0 and stat.S_ISREG(st.st_mode) and not st.st_mode & 0o077,
        "invalid USB boot receipt",
    )
    verify_usb_controller(vfio=True)
    return True


def gpu_bridge_controls(pci=Path("/sys/bus/pci/devices")):
    # Only the two AMD bridges on the graphics board. Refuse any additional
    # children; never touch the host root port, NIC, NVMe, or USB controller.
    addresses = list(GPU_BRIDGES)
    paths = {a: (pci / a).resolve(strict=True) for a in addresses}
    downstream = paths[addresses[1]]
    require(downstream.parent == paths[addresses[0]], "GPU bridge ancestry changed")
    require(
        all((pci / a).resolve(strict=True).parent == downstream for a in PCI),
        "GPU no longer behind the expected bridges",
    )
    controls = {}
    for a, children in zip(addresses, ({addresses[1]}, set(PCI)), strict=True):
        node = paths[a]
        require(
            (node / "vendor").read_text().strip() == "0x1002"
            and (node / "device").read_text().strip() == GPU_BRIDGES[a]
            and (node / "class").read_text().strip() == "0x060400"
            and {p.name for p in node.glob("????:??:??.?")} == children,
            f"not an exclusive graphics-board bridge: {a}",
        )
        controls[a] = node / "power/control"
    return controls


def bridge_power_plan(controls):
    plan = {a: p.read_text().strip() for a, p in controls.items()}
    require(
        all(mode in ("auto", "on") for mode in plan.values()),
        "unknown PCI bridge power policy",
    )
    return plan


def apply_bridge_power(plan, *, hold):
    controls = gpu_bridge_controls()
    require(
        plan.keys() == controls.keys()
        and all(mode in ("auto", "on") for mode in plan.values()),
        "invalid PCI bridge power receipt",
    )
    addresses = list(controls)
    for a in addresses if hold else reversed(addresses):
        target = "on" if hold else plan[a]
        control = controls[a]
        if control.read_text().strip() != target:
            control.write_text(target + "\n")
        require(
            control.read_text().strip() == target,
            f"PCI bridge power policy not applied: {a}",
        )


def assert_bridge_power_held(plan):
    controls = gpu_bridge_controls()
    require(
        plan.keys() == controls.keys()
        and all(mode in ("auto", "on") for mode in plan.values()),
        "missing or invalid PCI bridge power receipt",
    )
    require(
        all(mode == "on" for mode in bridge_power_plan(controls).values()),
        "GPU bridge power hold lost; refusing a risky teardown",
    )


def board_d3cold_controls():
    bridges = gpu_bridge_controls()  # Same exclusive topology proof as bridge PM.
    base = Path("/sys/bus/pci/devices")
    return {a: base / a / "d3cold_allowed" for a in (*bridges, *PCI)}


def d3cold_plan():
    plan = {a: p.read_text().strip() for a, p in board_d3cold_controls().items()}
    require(
        all(v in ("0", "1") for v in plan.values()), "unknown GPU board D3cold policy"
    )
    return plan


def apply_d3cold_plan(plan, *, block):
    controls = board_d3cold_controls()
    require(
        plan.keys() == controls.keys() and all(v in ("0", "1") for v in plan.values()),
        "invalid GPU board D3cold receipt",
    )
    addresses = list(controls)
    for a in addresses if block else reversed(addresses):
        p = controls[a]
        target = "0" if block else plan[a]
        if p.read_text().strip() != target:
            p.write_text(target + "\n")
        require(p.read_text().strip() == target, f"GPU D3cold policy not applied: {a}")


def assert_d3cold_blocked():
    require(
        all(v == "0" for v in d3cold_plan().values()),
        "GPU board D3cold block lost; no native probe allowed",
    )


def require_gpu_d0(pci=Path("/sys/bus/pci/devices")):
    # Cached kernel power state only. Do not touch BAR/PCI config or try to wake
    # a device that has already fallen into the failed D3cold transition.
    gpu = next(iter(PCI))
    state = (pci / gpu / "power_state").read_text().strip()
    require(
        state == "D0",
        f"GPU power state is {state!r}, not D0; no native probe submitted",
    )


def verify_gpu_config(pci=Path("/sys/bus/pci/devices")):
    # Real PCI config-space read, not cached sysfs vendor/device values.
    # May runtime-resume the function: attended split trials only.
    for addr, ident in zip(
        PCI, (bytes.fromhex("02107e74"), bytes.fromhex("021030ab")), strict=True
    ):
        with (pci / addr / "config").open("rb", buffering=0) as config:
            data = config.read(4)
        require(
            data == ident,
            f"{addr}: PCI config ID {data.hex() or 'unreadable'}; refusing next stage",
        )
        print(f"PCI {addr}: live config ID {data.hex()} verified", flush=True)


def fields(data):
    return dict(line.split("=", 1) for line in data.splitlines())


def status():
    return json.loads(run(STATUS, "--json", timeout=27))


def preflight(s):
    require(
        s["network"]
        and s["network"]["bridge"] == "up"
        and s["network"]["ports"] == ["enp9s0"]
        and s["network"]["enp9s0_forwarding"]
        and s["network"]["online"] is True,
        "management network not confirmed",
    )
    require(
        all(
            s["services"][u] == "active"
            for u in ("sshd", "tailscaled", "NetworkManager", "rex", "hezu-surge-ios")
        ),
        "management service not active",
    )
    require(
        s["processes"]["scope"] == "system" and s["processes"]["skipped"] == 0,
        "incomplete process visibility",
    )


def guard_conditions():
    for unit, user in [
        ("niri.service", True),
        ("greetd.service", False),
        ("pc-strata.service", False),
        *((unit, True) for unit in AUDIO),
    ]:
        require(
            prop(unit, "LoadState", user) == "loaded", f"cannot verify gate: {unit}"
        )
        encoded = "".join(c if c.isalnum() else f"_{ord(c):02x}" for c in unit)
        rows = json.loads(
            run(
                "busctl",
                "--user" if user else "--system",
                "--json=short",
                "get-property",
                "org.freedesktop.systemd1",
                f"/org/freedesktop/systemd1/unit/{encoded}",
                "org.freedesktop.systemd1.Unit",
                "Conditions",
                user=user,
            )
        )["data"]
        require(
            any(
                row[:4] == ["ConditionPathExists", False, True, str(GATE)]
                for row in rows
            ),
            f"gate condition not loaded: {unit}",
        )


def seat():
    return string("loginctl", "show-seat", "seat0", "-p", "ActiveSession", "--value")


def niri_endpoint():
    s = seat()
    require(s.isdecimal(), "no seat0 desktop session")
    options = ("Name", "Remote", "Service", "Type", "Active")
    login = fields(
        string(
            "loginctl", "show-session", s, *(arg for k in options for arg in ("-p", k))
        )
    )
    require(
        login
        == {
            "Name": "keke",
            "Remote": "no",
            "Service": "greetd",
            "Type": "wayland",
            "Active": "yes",
        },
        "not the PC Niri session",
    )
    pid = prop("niri.service", "MainPID", True)
    require(pid.isdecimal() and int(pid) > 1, "Niri PID unknown")
    matches = list(RUNTIME.glob(f"niri.wayland-*.{pid}.sock"))
    require(
        len(matches) == 1
        and stat.S_ISSOCK(matches[0].lstat().st_mode)
        and matches[0].stat().st_uid == 1000,
        "Niri socket not verified",
    )
    return s, pid, matches[0]


def probe_niri():
    endpoint = niri_endpoint()
    try:
        require(
            run(
                "niri",
                "msg",
                "--json",
                "version",
                user=True,
                timeout=4,
                env={"NIRI_SOCKET": str(endpoint[2])},
            ).strip(),
            "Niri returned no version",
        )
    except subprocess.TimeoutExpired as exc:
        raise Refused("Niri read-only IPC is unresponsive; no handoff started") from exc
    return endpoint


def greetd_seat_details(session):
    require(session.isdecimal(), "invalid seat session ID")
    keys = (
        "Name",
        "Seat",
        "TTY",
        "Remote",
        "Service",
        "Type",
        "Class",
        "Active",
        "State",
        "Scope",
    )
    return fields(
        string(
            "loginctl",
            "show-session",
            session,
            *(arg for k in keys for arg in ("-p", k)),
        )
    )


def known_greetd_seat(session, *, closing=False):
    if not session.isdecimal():
        return False
    try:
        info = greetd_seat_details(session)
    except Refused:
        # logind can retire the seat between the two reads. Recheck on the
        # next poll instead of assuming a failed query means it is gone.
        return False
    identity = {
        "Name": "keke",
        "Seat": "seat0",
        "TTY": "tty1",
        "Remote": "no",
        "Service": "greetd",
        "Scope": f"session-{session}.scope",
    }
    if any(info.get(k) != value for k, value in identity.items()):
        return False
    if closing:
        return (
            info.get("Type") == "tty"
            and info.get("State") == "closing"
            and info.get("Class") in ("greeter", "user")
        )
    return (
        info.get("Class") == "greeter"
        and info.get("Type") in ("wayland", "tty")
        and info.get("Active") == "yes"
    )


def finish_graphical_exit(original_session):
    current = seat()
    require(
        lock_gone()
        and prop("niri.service", user=True) == "inactive"
        and (
            current in ("", original_session)
            or (GATE.exists() and known_greetd_seat(current))
        ),
        "unexpected graphical session or active locker; no PCI change authorized",
    )
    if current not in ("", original_session):
        print(
            "Stopping the gated greetd fallback after verified compositor and locker exit.",
            flush=True,
        )
    ctl("stop", "greetd.service")

    def seat_drained():
        remaining = seat()
        # A tty-only closing logind record can outlive the compositor and
        # greetd. Only allow a previously identified seat, never a new one.
        # The caller still checks every GPU/audio FD before touching PCI.
        return not remaining or (
            remaining in (original_session, current)
            and known_greetd_seat(remaining, closing=True)
        )

    wait_for(
        lambda: (
            prop("graphical-session.target", user=True) == "inactive"
            and prop("niri.service", user=True) == "inactive"
            and prop("greetd.service") == "inactive"
            and seat_drained()
            and lock_gone()
        ),
        20,
        "graphical session still active",
    )


def terminate_verified_niri(endpoint):
    pid = endpoint[1]
    require(GATE.exists(), "refusing to stop Niri without a closed GPU gate")
    try:
        fd = os.pidfd_open(int(pid))
    except ProcessLookupError as exc:
        raise Refused("Niri already exited; recheck session status") from exc
    try:
        require(niri_endpoint() == endpoint, "graphical session changed before force")
        proc = Path("/proc") / pid
        require(
            proc.stat().st_uid == 1000
            and (proc / "comm").read_text().strip() == "niri",
            "not the expected Niri process",
        )
        stopped = assert_desktop_kernel_progress(pid)
        print(
            "Force: asking only the verified Niri process to terminate; waiting for normal locker release.",
            flush=True,
        )
        signal.pidfd_send_signal(fd, signal.SIGTERM)
        if stopped:
            # A job-control stop otherwise prevents delivery of the pending
            # TERM. Resume only that same process, never its session/cgroup.
            try:
                signal.pidfd_send_signal(fd, signal.SIGCONT)
            except ProcessLookupError:
                pass
    finally:
        os.close(fd)


def quit_niri(expected=None, *, force=False):
    endpoint = niri_endpoint()
    require(
        expected is None or expected == endpoint,
        "graphical session changed since preflight",
    )
    s, _, sock = endpoint
    # Quit is explicitly allowed by Niri during the Wayland session lock. The
    # compositor terminates; there is no authentication-success or unlock call.
    if force:
        terminate_verified_niri(endpoint)
    else:
        print("Requesting normal Niri exit.", flush=True)
        try:
            run(
                "niri",
                "msg",
                "action",
                "quit",
                "-s",
                user=True,
                env={"NIRI_SOCKET": str(sock)},
            )
        except subprocess.TimeoutExpired as exc:
            raise Refused(
                "Niri quit timed out; request may be pending; no PCI change authorized"
            ) from exc
        except Refused:
            # IPC can close before acknowledging quit; verify real exit below.
            print(
                "Niri IPC did not acknowledge quit; checking actual exit.", flush=True
            )
    wait_for(
        lambda: prop("niri.service", user=True) == "inactive",
        18,
        "compositor did not exit",
    )
    wait_for(lock_gone, 12, "locker still present; leaving it alone")
    finish_graphical_exit(s)
    print("Niri exited, locker released, graphical session inactive.", flush=True)


def drain_audio():
    # Remove socket activation first. A client with a stale Pulse/PipeWire
    # connection must not reopen HDMI audio during the release check.
    ctl("stop", *AUDIO[:2], user=True)
    ctl("stop", *AUDIO[2:], user=True)
    wait_for(
        lambda: all(prop(u, user=True) == "inactive" for u in AUDIO),
        12,
        "PC audio units did not stop",
    )


def lock_gone():
    s = status()
    return (
        s["processes"]["skipped"] == 0
        and s["flocks"]["screen"] in ("free", "absent")
        and not any(
            v.split(":", 1)[1].startswith(("swaylock", "screen-lock"))
            for v in s["processes"]["relevant"]
        )
    )


def no_gpu_users():
    s = status()
    preflight(s)
    require(
        not s["processes"]["relevant"] and not s["processes"]["open_fds"],
        "GPU, guest or locker still in use",
    )
    # Catch aliases and held device mappings, not just /proc link text.
    rdevs, mapped = set(), set()
    for node in s["nodes"]:
        st = os.stat(node)
        rdevs.add((stat.S_IFMT(st.st_mode), st.st_rdev))
        mapped.add(
            (
                f"{os.major(st.st_dev):02x}:{os.minor(st.st_dev):02x}".encode(),
                str(st.st_ino).encode(),
            )
        )
    for proc in Path("/proc").iterdir():
        if not proc.name.isdecimal():
            continue
        try:
            for fd in (proc / "fd").iterdir():
                try:
                    st = fd.stat()
                except (FileNotFoundError, ProcessLookupError):
                    continue
                require(
                    (stat.S_IFMT(st.st_mode), st.st_rdev) not in rdevs,
                    "device FD still open",
                )
            with (proc / "maps").open("rb") as maps:
                for line in maps:
                    cols = line.split(None, 5)
                    require(
                        (cols[3], cols[4]) not in mapped, "device mapping still open"
                    )
        except (FileNotFoundError, ProcessLookupError):
            continue


def invoke_client(action, model=""):
    return json.loads(
        run(
            sys.executable,
            "-ISB",
            __file__,
            "router",
            action,
            model,
            user=True,
            timeout=26,
        )
    )


def client(action, model):
    require(os.getuid() == os.geteuid() == 1000, "router queries are unprivileged")
    require(action in ("health", "unload"), "invalid router action")
    conn = http.client.HTTPConnection("127.0.0.1", 9931, timeout=21)
    try:
        if action == "unload":
            require(model in MODELS, "unknown model")
            conn.request(
                "POST",
                "/models/unload",
                json.dumps({"model": model}),
                {"Content-Type": "application/json"},
            )
        else:
            conn.request("GET", "/health")
        response = conn.getresponse()
        require(response.status == 200, "router refused request")
        print(json.dumps(json.loads(response.read(65536))))
    finally:
        conn.close()


def prepare_performance_xml(doc):
    memory, current, vcpu = (
        doc.find(tag) for tag in ("memory", "currentMemory", "vcpu")
    )
    cpu = doc.find("cpu")
    topology = cpu.find("topology") if cpu is not None else None
    require(
        memory is not None
        and current is not None
        and vcpu is not None
        and cpu is not None
        and cpu.get("mode") == "host-passthrough"
        and topology is not None
        and all(
            doc.find(tag) is None
            for tag in (
                "cputune",
                "vcpus",
                "memoryBacking",
                "maxMemory",
                "memtune",
                "numatune",
            )
        ),
        "unexpected persistent CPU or memory layout for performance profile",
    )
    require(
        vcpu.get("current") is None
        and topology.get("sockets") == "1"
        and topology.get("threads") == "2"
        and all(topology.get(k, "1") == "1" for k in ("dies", "clusters")),
        "unexpected persistent guest topology",
    )
    for node in (memory, current):
        node.set("unit", "KiB")
        node.text = str(WINDOWS_MEMORY_GIB * GIB // 1024)
    vcpu.text = str(len(WINDOWS_CPUS))
    topology.set("cores", str(len(WINDOWS_CPUS) // 2))
    tuning = ET.Element("cputune")
    doc.insert(list(doc).index(vcpu) + 1, tuning)
    for i, cpu_id in enumerate(WINDOWS_CPUS):
        ET.SubElement(tuning, "vcpupin", vcpu=str(i), cpuset=str(cpu_id))
    ET.SubElement(tuning, "emulatorpin", cpuset="0,8")


def verify_performance_xml(doc):
    memory = str(WINDOWS_MEMORY_GIB * GIB // 1024)
    require(
        all(
            doc.find(tag) is not None
            and doc.find(tag).get("unit") == "KiB"
            and doc.findtext(tag) == memory
            for tag in ("memory", "currentMemory")
        )
        and doc.findtext("vcpu") == str(len(WINDOWS_CPUS)),
        "runtime guest CPU or memory budget mismatch",
    )
    require(
        [(x.get("vcpu"), x.get("cpuset")) for x in doc.findall("cputune/vcpupin")]
        == [(str(i), str(cpu_id)) for i, cpu_id in enumerate(WINDOWS_CPUS)]
        and doc.find("cputune/emulatorpin") is not None
        and doc.find("cputune/emulatorpin").get("cpuset") == "0,8",
        "runtime guest CPU pinning mismatch",
    )


def verify_performance_host(cpu_sys=Path("/sys/devices/system/cpu")):
    require(
        (cpu_sys / "online").read_text().strip() == "0-15",
        "Windows performance profile requires all 16 host threads online",
    )
    for i in range(8):
        expected = f"{i},{i + 8}"
        for t in (i, i + 8):
            actual = (
                (cpu_sys / f"cpu{t}/topology/thread_siblings_list").read_text().strip()
            )
            require(
                actual == expected,
                "unexpected host SMT pairing; refusing guest CPU pinning",
            )


def read_arc():
    values = {
        p[0]: int(p[2])
        for ln in ARC_STATS.read_text().splitlines()
        if len(p := ln.split()) == 3 and p[0] in ("size", "c_min", "c_max")
    }
    require(values.keys() == {"size", "c_min", "c_max"}, "missing OpenZFS ARC counters")
    return values


def mem_available():
    values = [
        ln.split()
        for ln in MEMINFO.read_text().splitlines()
        if ln.startswith("MemAvailable:")
    ]
    require(
        len(values) == 1 and len(values[0]) == 3 and values[0][2] == "kB",
        "unverified Linux MemAvailable",
    )
    return int(values[0][1]) * 1024


def plan_arc():
    arc = read_arc()
    configured = int(ARC_LIMIT.read_text())
    require(
        0 < arc["c_min"] < WINDOWS_ARC_LIMIT
        and arc["c_min"] < arc["c_max"]
        and configured in (0, arc["c_max"]),
        "unsupported ARC min/max policy for this profile",
    )
    return {"configured": configured, "effective": arc["c_max"]}


def arc_budget_ready(plan):
    state = read_arc()
    limit = min(plan["effective"], WINDOWS_ARC_LIMIT)
    return (
        state["c_max"] == limit
        and state["size"] <= limit + GIB // 2
        and mem_available() >= WINDOWS_MIN_AVAILABLE
    )


def largest_user_processes(uid, *, proc=Path("/proc"), count=5):
    rows = []
    for path in proc.iterdir():
        if not path.name.isascii() or not path.name.isdecimal():
            continue
        try:
            data = dict(
                line.split(":", 1)
                for line in (path / "status").read_text(errors="replace").splitlines()
                if ":" in line
            )
            if int(data["Uid"].split()[0]) != uid:
                continue
            rss = int(data["VmRSS"].split()[0]) * 1024
            if rss >= GIB // 4:
                name = re.sub(r"[^ -~]", "?", data["Name"].strip())[:80]
                rows.append((rss, int(path.name), name))
        except (OSError, ValueError, KeyError, IndexError):
            continue  # Processes may disappear while enumerating.
    return sorted(rows, reverse=True)[:count]


def prompt_for_memory():
    require(
        sys.stdin.isatty(), "no interactive terminal for memory recovery; no PCI change"
    )
    print(
        "Save your work and close unused applications yourself. vpc will not kill them.",
        flush=True,
    )
    rows = largest_user_processes(pwd.getpwnam("keke").pw_uid)
    if rows:
        print(
            "Largest user processes by RSS (shared memory can be counted more than once):",
            flush=True,
        )
        for rss, pid, name in rows:
            print(f"  {rss / GIB:6.2f} GiB  PID {pid:<8d} {name}", flush=True)
    else:
        print(
            "No large process owned by keke was found; other users and kernel memory are not listed.",
            flush=True,
        )
    while True:
        try:
            if (
                input("Press Enter to recheck free memory, or Ctrl-C to cancel drop: ")
                == ""
            ):
                return
        except (EOFError, KeyboardInterrupt) as exc:
            raise Refused("memory recovery cancelled; no PCI change") from exc


@contextlib.contextmanager
def cancel_memory_on_disconnect():
    def cancel(_sig, _frame):
        raise Refused("memory recovery cancelled; no PCI change")

    handlers = {
        sig: signal.signal(sig, cancel)
        for sig in (signal.SIGHUP, signal.SIGTERM, signal.SIGINT)
    }
    try:
        yield
    finally:
        for sig, old in handlers.items():
            signal.signal(sig, old)


def apply_arc_budget(plan, *, assist=False):
    state = read_arc()
    limit = min(plan["effective"], WINDOWS_ARC_LIMIT)
    require(
        state["c_max"] == plan["effective"]
        and int(ARC_LIMIT.read_text()) == plan["configured"],
        "ARC policy changed since preflight",
    )
    if state["c_max"] != limit:
        ARC_LIMIT.write_text(f"{limit}\n")
    require(
        read_arc()["c_max"] == limit, "OpenZFS did not accept the Windows ARC budget"
    )
    print(
        f"Waiting for ARC reclaim and at least {WINDOWS_MIN_AVAILABLE // GIB} GiB MemAvailable before touching the desktop.",
        flush=True,
    )
    try:
        wait_for(
            lambda: arc_budget_ready(plan),
            55,
            "ARC reclaim or host RAM headroom not sufficient",
        )
        return
    except Refused:
        if not assist:
            raise Refused(
                f"ARC reclaim or host RAM headroom not sufficient (ARC {read_arc()['size'] / GIB:.2f} GiB, MemAvailable {mem_available() / GIB:.2f} GiB); no PCI change"
            ) from None
    while not arc_budget_ready(plan):
        arc = read_arc()
        require(arc["c_max"] == limit, "ARC limit changed while waiting; no PCI change")
        print(
            f"Host is still in Linux: ARC {arc['size'] / GIB:.2f} GiB, MemAvailable {mem_available() / GIB:.2f} / {WINDOWS_MIN_AVAILABLE / GIB:.0f} GiB required.",
            flush=True,
        )
        prompt_for_memory()


def restore_arc(plan):
    if plan is None:
        return
    # Zero requests the automatic policy at module load, but at runtime it
    # does not restore the effective cap. Restore that cap first, then zero.
    assert_guest_stopped()
    configured, effective = plan["configured"], plan["effective"]
    held = min(effective, WINDOWS_ARC_LIMIT)
    require(
        configured in (0, effective)
        and int(ARC_LIMIT.read_text()) in (configured, held, effective)
        and read_arc()["c_max"] in (held, effective),
        "ARC policy changed outside this handoff; inspect before restoring",
    )
    if read_arc()["c_max"] != effective:
        ARC_LIMIT.write_text(f"{effective}\n")
        require(
            read_arc()["c_max"] == effective,
            "failed to restore the original effective ARC limit",
        )
    if int(ARC_LIMIT.read_text()) != configured:
        ARC_LIMIT.write_text(f"{configured}\n")
    require(
        int(ARC_LIMIT.read_text()) == configured and read_arc()["c_max"] == effective,
        "original ARC policy not verified",
    )
    print("Original ZFS ARC policy restored.", flush=True)


def guest_pci(usb, *, split=True):
    # Only GPU/audio change drivers. The optional xHCI is already on VFIO.
    devices = {
        addr: (f"0000:07:00.{addr[-1]}", "no" if split else "yes") for addr in PCI
    }
    if usb:
        devices[USB_BDF] = ("0000:06:00.0", "no")
    return devices


def pci_attrs(bdf):
    domain, bus, slot, fn = re.split(r"[:.]", bdf)
    return {
        "domain": "0x" + domain,
        "bus": "0x" + bus,
        "slot": "0x" + slot,
        "function": "0x" + fn,
    }


def xml_bdf(address):
    require(address is not None, "missing PCI placement")
    domain, bus, slot, fn = (
        int(address.attrib[k], 16) for k in ("domain", "bus", "slot", "function")
    )
    return f"{domain:04x}:{bus:02x}:{slot:02x}.{fn:x}"


def verify_usb_slot(dev):
    # The existing spare port is independent of the virtual xHCI and the GPU.
    spare = dev.findall("controller[@type='pci'][@index='6']")
    require(
        len(spare) == 1
        and spare[0].get("model") == "pcie-root-port"
        and xml_bdf(spare[0].find("address")) == "0000:00:02.5"
        and not any(
            int(a.get("bus"), 16) == 6 for a in dev.findall("*/address[@type='pci']")
        ),
        "Windows USB requires free PCIe root port 6",
    )


def candidate(
    xml,
    *,
    split=False,
    windows_control=False,
    hyperv_vendor_trial=False,
    performance=False,
):
    doc = ET.fromstring(xml)
    dev = doc.find("devices")
    require(
        doc.get("type") == "kvm"
        and doc.findtext("name") == GUEST
        and doc.find("os/type").get("machine") == "pc-q35-11.1",
        "unexpected guest",
    )
    require(
        not dev.findall("hostdev")
        and not dev.findall("filesystem")
        and not dev.findall("interface[@type='hostdev']")
        and not dev.findall("redirdev"),
        "guest already shares host devices",
    )
    graphics = dev.findall("graphics")
    require(
        len(graphics) == 1
        and graphics[0].attrib
        == {"type": "vnc", "socket": "/run/pc-win-console/vnc.sock"}
        and dev.find("video/model").get("type") == "vga",
        "private VGA console missing",
    )
    require(
        dev.find("disk[@device='disk']/source").get("dev")
        == "/dev/zvol/pcpool/vm/windows"
        and dev.find("tpm/backend").get("version") == "2.0"
        and dev.find("interface/source").get("bridge") == "br0",
        "guest storage, TPM or bridge changed",
    )
    used = {
        tuple(int(a.get(k), 16) for k in ("bus", "slot", "function"))
        for a in dev.findall("*/address[@type='pci']")
    }
    require(
        (0, 2, 6) not in used
        and not any(bus == 7 for bus, _, _ in used)
        and dev.find("controller[@type='pci'][@index='7']") is None,
        "PCI placement collision",
    )
    require(
        dev.find("controller[@type='pci'][@index='1']/address").get("multifunction")
        == "on",
        "root port placement changed",
    )
    usb = windows_control and boot_usb_reserved()
    if usb:
        verify_usb_slot(dev)
    elif windows_control:
        print(
            "No boot USB reservation; using GPU/audio only. USB drivers unchanged.",
            flush=True,
        )
    port = ET.SubElement(
        dev, "controller", type="pci", index="7", model="pcie-root-port"
    )
    ET.SubElement(port, "model", name="pcie-root-port")
    ET.SubElement(port, "target", chassis="7", port="0x16")
    ET.SubElement(
        port,
        "address",
        type="pci",
        domain="0x0000",
        bus="0x00",
        slot="0x02",
        function="0x6",
    )
    for host, (guest, managed) in guest_pci(usb, split=split).items():
        device = ET.SubElement(
            dev,
            "hostdev",
            mode="subsystem",
            type="pci",
            managed=managed,
        )
        ET.SubElement(ET.SubElement(device, "source"), "address", **pci_attrs(host))
        addr = ET.SubElement(device, "address", type="pci", **pci_attrs(guest))
        if guest == "0000:07:00.0":
            addr.set("multifunction", "on")
    if performance:
        require(
            windows_control and split,
            "performance profile requires the controlled split handoff",
        )
        prepare_performance_xml(doc)
    if hyperv_vendor_trial:
        hyperv = doc.find("features/hyperv")
        require(
            windows_control and hyperv is not None and hyperv.find("vendor_id") is None,
            "unexpected Hyper-V configuration for the Windows output trial",
        )
        ET.SubElement(hyperv, "vendor_id", state="on", value="AuthenticAMD")
    if windows_control:
        require(
            split
            and all(
                c.find("target").get("name") != CONTROL_NAME
                for c in dev.findall("channel")
                if c.find("target") is not None
            ),
            "unexpected Windows control channel",
        )
        ch = ET.SubElement(dev, "channel", type="unix")
        ET.SubElement(ch, "source", mode="bind", path=str(CONTROL_SOCKET))
        ET.SubElement(ch, "target", type="virtio", name=CONTROL_NAME)
    return ET.tostring(doc)


def send_control(client, action, ident):
    request = {"version": 1, "id": ident, "action": action}
    client.settimeout(4)
    try:
        client.sendall((json.dumps(request) + "\n").encode("ascii"))
    except OSError as exc:
        raise Refused(f"Windows {action} send unconfirmed; do not repeat") from exc


def check_control_reply(client, action, ident, deadline):
    expected = {
        "ready": "ready",
        "start": "stream-started",
        "prepare": "gpu-disabled",
        "shutdown": "shutdown-requested",
    }
    reply = b""
    timeout = f"Windows {action} reply timed out; do not repeat"
    disconnected = f"Windows control disconnected during {action}; do not repeat"
    while b"\n" not in reply and len(reply) < 2048:
        remaining = deadline - time.monotonic()
        require(remaining > 0, timeout)
        client.settimeout(remaining)
        try:
            part = client.recv(2048 - len(reply))
        except TimeoutError as exc:
            raise Refused(timeout) from exc
        except OSError as exc:
            raise Refused(disconnected) from exc
        require(part, disconnected)
        reply += part
    require(
        reply.endswith(b"\n") and reply.count(b"\n") == 1,
        f"invalid Windows {action} response frame",
    )
    try:
        response = json.loads(reply)
    except (ValueError, UnicodeError) as exc:
        raise Refused(f"invalid Windows {action} response") from exc
    require(
        response == {"version": 1, "id": ident, "status": expected[action]},
        f"Windows did not verify {action}; no fallback",
    )


def control_reply(client, action, ident=None):
    # Never replay a command that can change a device, service or power state.
    ident = ident or secrets.token_hex(16)
    send_control(client, action, ident)
    check_control_reply(client, action, ident, time.monotonic() + 30)


def wait_for_windows_agent(client, connected):
    # OVMF can open a named virtio port and then reset its queues on
    # ExitBootServices. Only a correlated reply proves that KekeVPC is there.
    deadline = time.monotonic() + 105
    probe = None
    while True:
        online = connected()
        remaining = deadline - time.monotonic()
        require(remaining > 0, "Windows ready timed out; GPU start not sent")
        if online and probe is None:
            probe = secrets.token_hex(16)
            send_control(client, "ready", probe)
        elif not online and probe is not None:
            # Only a guest port close before the first reply byte permits a
            # fresh read-only probe on reopen. Never reconnect the host socket.
            print("Boot port closed before ready; waiting for KekeVPC.", flush=True)
            probe = None
        if select.select([client], [], [], min(0.25, remaining))[0]:
            require(
                probe is not None, "unexpected Windows control data or EOF before ready"
            )
            check_control_reply(client, "ready", probe, deadline)
            require(connected(), "Windows port closed after ready; GPU start not sent")
            return


def windows_channel_state():
    xml = ET.fromstring(virsh("dumpxml", GUEST, readonly=True))
    channels = [
        c
        for c in xml.findall("devices/channel")
        if c.find("target") is not None and c.find("target").get("name") == CONTROL_NAME
    ]
    require(
        len(channels) == 1
        and channels[0].get("type") == "unix"
        and channels[0].find("source") is not None
        and channels[0].find("source").get("path") == str(CONTROL_SOCKET),
        "unverified Windows control channel",
    )
    return xml.findtext("uuid"), channels[0].find("target").get("state")


@contextlib.contextmanager
def windows_control_connection(*, startup=False):
    require(vm_state() == "running", "Windows control requires a running guest")
    uuid, _ = windows_channel_state()
    require(bool(uuid), "Windows control guest identity missing")
    uid = pwd.getpwnam("qemu-libvirtd").pw_uid
    st = CONTROL_SOCKET.lstat()
    require(
        stat.S_ISSOCK(st.st_mode) and st.st_uid == uid,
        "unexpected Windows control socket owner",
    )
    # A Windows vioserial read may return EOF while the host side is closed.
    # Connect first and keep that peer alive while Windows opens its end.
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as con:
        con.settimeout(4)
        con.connect(str(CONTROL_SOCKET))
        pid, peer, _ = struct.unpack(
            "3i", con.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12)
        )
        require(pid > 1 and peer == uid, "unexpected Windows control peer")

        def connected():
            current, state = windows_channel_state()
            now = CONTROL_SOCKET.lstat()
            require(
                current == uuid
                and (now.st_dev, now.st_ino, now.st_uid) == (st.st_dev, st.st_ino, uid),
                "Windows control guest or socket changed",
            )
            require(
                state in ("connected", "disconnected"), "unknown Windows port state"
            )
            return state == "connected"

        if startup:
            wait_for_windows_agent(con, connected)
        else:
            # The ready preflight requires Sunshine stopped, not true on get.
            wait_for(
                connected,
                15,
                "Windows control agent is not connected; use the VGA console",
            )
        yield con


def vm_state():
    return virsh("domstate", GUEST, readonly=True).decode().strip()


def verify_runtime_xml(base, *, split, performance=False):
    require(
        virsh("dumpxml", "--inactive", GUEST, readonly=True) == base,
        "persistent definition changed",
    )
    active = ET.fromstring(virsh("dumpxml", GUEST, readonly=True))
    require(
        active.findtext("uuid") == ET.fromstring(base).findtext("uuid"),
        "guest identity mismatch",
    )
    hosts = active.findall("devices/hostdev")
    # A switch must not strand a running guest launched by the old managed
    # controller. Only its original gate can authorize that legacy XML.
    marker = json.loads(GATE.read_text())
    require(marker["uuid"] == active.findtext("uuid"), "handoff identity changed")
    legacy = marker.get("windows_usb") is True
    usb = marker.get("windows_control", False) and boot_usb_reserved()
    expected = guest_pci(usb, split=split)
    if legacy:
        require(
            not usb and split and marker.get("windows_control"),
            "conflicting USB receipt",
        )
        expected[USB_BDF] = ("0000:06:00.0", "yes")
        verify_usb_controller(vfio=True)
    require(
        len(hosts) == len(expected)
        and not active.findall("devices/interface[@type='hostdev']")
        and not active.findall("devices/redirdev")
        and all(h.get("type") == "pci" for h in hosts),
        "incorrect guest devices",
    )
    require(
        {
            xml_bdf(h.find("source/address")): (
                xml_bdf(h.find("address")),
                h.get("managed"),
            )
            for h in hosts
        }
        == expected,
        "wrong PCI functions, management or guest placement",
    )
    require(set(drivers().values()) == {"vfio-pci"}, "device not bound to VFIO")
    if performance:
        verify_performance_xml(active)
    return expected


def verify_running(base, *, expected_state="paused", split=False, performance=False):
    require(vm_state() == expected_state, f"VM is not {expected_state}")
    expected = verify_runtime_xml(base, split=split, performance=performance)
    vnc = Path("/run/pc-win-console/vnc.sock")
    s = vnc.lstat()
    qemu_uid = pwd.getpwnam("qemu-libvirtd").pw_uid
    require(
        stat.S_ISSOCK(s.st_mode) and s.st_uid == qemu_uid and not s.st_mode & 7,
        "private console not ready",
    )
    with socket.socket(socket.AF_UNIX) as sock:
        sock.settimeout(4)
        sock.connect(str(vnc))
        pid, uid, _ = struct.unpack(
            "3i", sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12)
        )
        require(
            uid == qemu_uid
            and sock.recv(12, socket.MSG_WAITALL).startswith(b"RFB 003."),
            "console peer not verified",
        )
    proc = Path("/proc") / str(pid)
    require(
        proc.stat().st_uid == qemu_uid
        and (vnc.stat().st_ino, vnc.stat().st_dev) == (s.st_ino, s.st_dev),
        "QEMU identity changed",
    )
    fds = {os.readlink(fd) for fd in (proc / "fd").iterdir()}
    verify_guest_fds(fds, expected)


def verify_guest_fds(fds, expected, pci=Path("/sys/bus/pci/devices")):
    nodes = [pci / bdf for bdf in expected]
    groups = {
        f"/dev/vfio/{(p / 'iommu_group').resolve(strict=True).name}" for p in nodes
    }
    cdevs = {
        f"/dev/vfio/devices/{d.name}"
        for p in nodes
        for d in (p / "vfio-dev").glob("vfio*")
    }
    opened = {f for f in fds if f.startswith("/dev/vfio/") and f != "/dev/vfio/vfio"}
    require(
        "/dev/kvm" in fds
        and len(opened) == len(nodes)
        and opened in (groups, cdevs)
        and not any(f.startswith("/dev/bus/usb/") for f in fds),
        "QEMU device FDs not verified",
    )


@contextlib.contextmanager
def image_flock():
    # An unprivileged helper holds the existing image job lock throughout the
    # transition. It checks the same inode as the producer; it does not open
    # a path from the user's home with root credentials.
    account = pwd.getpwnam("keke")
    require(account.pw_uid == 1000, "unexpected desktop UID")
    with subprocess.Popen(
        [sys.executable, "-ISB", __file__, "image-lock"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        cwd="/",
        env={"HOME": account.pw_dir},
        user=account.pw_uid,
        group=account.pw_gid,
        extra_groups=[],
    ) as child:
        try:

            def verify():
                child.stdin.write(b"v")
                child.stdin.flush()
                require(
                    select.select([child.stdout], [], [], 4)[0]
                    and child.stdout.readline() == b"HELD\n",
                    "image generation active or lock unavailable",
                )

            verify()
            yield verify
        finally:
            child.stdin.close()
            if child.poll() is None:
                try:
                    child.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    child.kill()  # This is only our short-lived flock helper.
                    child.wait()


def image_lock():
    require(os.getuid() == os.geteuid() == 1000, "image lock is unprivileged")
    path = Path.home() / ".local/share/pc-qwen-image/.generate.lock"
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    st = os.fstat(fd)
    require(
        st.st_uid == 1000 and stat.S_ISREG(st.st_mode) and st.st_nlink == 1,
        "wrong image lock inode",
    )
    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    while sys.stdin.buffer.read(1) == b"v":
        require(os.path.samestat(st, path.lstat()), "image lock changed")
        print("HELD", flush=True)


def connectors():
    return list(
        (Path("/sys/bus/pci/devices") / next(iter(PCI)) / "drm").glob(
            "card*/card*-*/status"
        )
    )


def restore_linux(bridge_pm=None, *, d3cold=None):
    require(vm_state() == "shut off", "guest has not shut down")
    print(
        "Verifying native drivers for the GPU and HDMI audio before starting Linux services.",
        flush=True,
    )
    wait_for(is_native, 25, "native PCI drivers did not return; start gate retained")
    require(
        lock_gone()
        and prop("niri.service", user=True) == "inactive"
        and prop("graphical-session.target", user=True) == "inactive"
        and prop("greetd.service") == "inactive",
        "graphical exit uncertain; start gate retained",
    )
    drain_audio()
    no_gpu_users()
    require(connectors(), "DRM connectors did not return")
    if d3cold is not None:
        apply_d3cold_plan(d3cold, block=False)
    if bridge_pm is not None:
        apply_bridge_power(bridge_pm, hold=False)
        print("Restored the GPU bridges’ original runtime power policy.", flush=True)
    unbound_gpu_marker().unlink(missing_ok=True)
    GATE.with_name("windows-shutdown-submitted").unlink(missing_ok=True)
    GATE.unlink()
    # These are the specific units this transaction stops, not the user manager.
    ctl("start", *AUDIO, user=True)
    ctl("start", "greetd.service", "pc-strata.service")

    def router_ready():
        try:
            return invoke_client("health").get("gpu_handoff_blocked") is False
        except Refused:
            return False

    wait_for(router_ready, 18, "model router missing or still blocked")
    print(
        "Native GPU restored; router empty at startup. Desktop uses normal autologin and idle locking."
    )


def serve_config():
    return json.loads(run("tailscale", "serve", "status", "--json")) or {}


def console_available():
    top = serve_config()
    layers = [top, *top.get("Foreground", {}).values()]
    require(
        all(
            "8443" not in c.get("TCP", {})
            and not c.get("AllowFunnel", {}).get(CONSOLE_HOST)
            for c in layers
        ),
        "Tailscale HTTPS port 8443 already in use",
    )


def console_mapping(c):
    return (
        c.get("TCP", {}).get("8443", {}).get("HTTPS") is True
        and not c.get("AllowFunnel", {}).get(CONSOLE_HOST)
        and c.get("Web", {})
        .get(CONSOLE_HOST, {})
        .get("Handlers", {})
        .get("/", {})
        .get("Proxy")
        == CONSOLE_PROXY
    )


def console_start():
    try:
        ctl("start", CONSOLE_UNITS[0])
        wait_for(
            lambda: any(
                console_mapping(c)
                for c in serve_config().get("Foreground", {}).values()
            ),
            15,
            "Tailscale did not register the console",
        )
        print(f"Windows console (Tailscale): https://{CONSOLE_HOST}/", flush=True)
    except (Refused, OSError, ValueError, subprocess.SubprocessError):
        print("Windows is running, but no web console was confirmed.", file=sys.stderr)
        console_stop()
        raise


def console_stop():
    ctl("stop", *CONSOLE_UNITS)
    wait_for(
        lambda: (
            not any(
                console_mapping(c)
                for c in serve_config().get("Foreground", {}).values()
            )
        ),
        8,
        "Tailscale console mapping did not close",
    )


def assert_guest_boot_policy():
    dom = virsh("dominfo", GUEST, readonly=True).decode()
    require(
        re.search(r"^Persistent:\s+yes$", dom, re.MULTILINE)
        and re.search(r"^Autostart:\s+disable$", dom, re.MULTILINE)
        and re.search(r"^Managed save:\s+no$", dom, re.MULTILINE),
        "unapproved guest boot policy",
    )


def start_vga():
    require(not GATE.exists() and is_native(), "GPU not owned by Linux; use vpc get")
    require(vm_state() == "shut off", "Windows already started")
    assert_guest_boot_policy()
    base = virsh("dumpxml", "--inactive", GUEST, readonly=True)
    candidate(base)  # Validate private VGA, no hostdev and unchanged storage layout.
    console_available()
    virsh("start", GUEST, timeout=70)
    console_start()


def shutdown_guest(state):
    require(
        state in ("running", "in shutdown", "shut off"),
        "guest is not in a safe state for normal shutdown",
    )
    if state == "running":
        print("Requesting normal Windows ACPI shutdown.", flush=True)
        try:
            virsh("shutdown", GUEST, "--mode", "acpi")
        except subprocess.TimeoutExpired as exc:
            raise Refused(
                "ACPI request unconfirmed; libvirt may still be handling it. Do not repeat until guest/PCI state is known."
            ) from exc
    print(
        "Waiting for libvirt to confirm guest shutdown and device teardown.", flush=True
    )
    try:
        wait_for(
            lambda: vm_state() == "shut off",
            150,
            "Windows has not shut down; no force-off was sent",
        )
    except subprocess.TimeoutExpired as exc:
        raise Refused(
            "libvirt stopped answering during guest shutdown/device teardown; return is unconfirmed. Do not repeat until guest/PCI state is known."
        ) from exc
    print("Libvirt confirmed Windows is shut off.", flush=True)


def stop_vga():
    require(not GATE.exists() and is_native(), "GPU handoff open; use vpc get")
    state = vm_state()
    if state != "shut off":
        base = virsh("dumpxml", "--inactive", GUEST, readonly=True)
        candidate(base)
        active = ET.fromstring(virsh("dumpxml", GUEST, readonly=True))
        require(
            active.findtext("uuid") == ET.fromstring(base).findtext("uuid")
            and not active.findall("devices/hostdev"),
            "unexpected running guest definition",
        )
    shutdown_guest(state)
    console_stop()
    print("Windows stopped; Linux GPU and model services were left alone.")


def check_model_locks(snapshot):
    for name in ("image_download", "chat_download", "prepare", "spare"):
        require(
            snapshot["flocks"].get(name) in ("free", "absent"),
            f"model job lock active or unknown: {name}",
        )


def reclaim_idle_models():
    snap = status()
    check_model_locks(snap)
    chat = snap["chat"]
    require(
        chat and chat["worker"] in ("idle", "unloaded"),
        "model busy or transitioning; no inference job was cancelled",
    )
    models = chat["models"]
    loaded = [model for model, state in models.items() if state == "loaded"]
    require(
        len(loaded) <= 1
        and (chat["worker"] == "idle") == bool(loaded)
        and all(state in ("loaded", "unloaded") for state in models.values()),
        "unexpected model state; nothing was unloaded",
    )
    if not loaded:
        return
    model = loaded[0]
    print(f"Unloading idle model {model} before reclaiming host memory.", flush=True)
    # The router also verifies idle under its own lock before unloading.
    require(
        invoke_client("unload", model) == {"success": True}, "idle model unload failed"
    )
    result = status()["chat"]
    require(
        result
        and result["worker"] == "unloaded"
        and result["models"] == dict.fromkeys(models, "unloaded"),
        "model unload not verified; no PCI change",
    )
    print(f"Idle model {model} unloaded; router has no model worker.", flush=True)


def drop(*, force=False, detach_only=False):
    require(
        not force_pending().exists(),
        "an attach submission is already recorded; do not retry",
    )
    retained = GATE.exists()
    require(not retained or force, "handoff already open; use vpc get")
    guard_conditions()
    before = status()
    preflight(before)
    require(
        is_native()
        and vm_state() == "shut off"
        and not virsh("list", "--name", readonly=True).strip(),
        "guest or native driver state not ready",
    )
    assert_guest_boot_policy()
    if WINDOWS_CONTROL:
        # On a fresh boot the module may not have been loaded. Load it with the
        # stage-2 modprobe policy before fencing Linux or stopping Niri.
        run("modprobe", "vfio_pci")
        require(
            Path("/sys/module/vfio_pci/parameters/disable_idle_d3").read_text().strip()
            == "Y"
            and is_native(),
            "VFIO power policy or native drivers differ from the validated setup",
        )
    if not detach_only:
        console_available()
    require(
        before["services"]["niri"] == "active"
        and before["services"]["pc-strata"] == "active",
        "desktop/router not active",
    )
    endpoint = niri_endpoint() if force else probe_niri()
    if force:
        assert_desktop_kernel_progress(endpoint[1])
    base = virsh("dumpxml", "--inactive", GUEST, readonly=True)
    windows_control = WINDOWS_CONTROL and not detach_only
    performance = WINDOWS_PERFORMANCE and windows_control
    if performance:
        verify_performance_host()
    xml = candidate(
        base,
        split=SPLIT_PCI,
        windows_control=windows_control,
        hyperv_vendor_trial=windows_control and WINDOWS_HYPERV_VENDOR_TRIAL,
        performance=performance,
    )
    marker = {
        "uuid": ET.fromstring(base).findtext("uuid"),
        "split_pci": SPLIT_PCI,
        "windows_control": windows_control,
    }
    committed = False
    quit_attempted = False
    pm_started = False
    arc_started = False
    if retained:
        saved = json.loads(GATE.read_text())
        require(saved["uuid"] == marker["uuid"], "guest identity changed")
        require(saved.get("split_pci", False) == SPLIT_PCI, "handoff PCI mode changed")
        marker["bridge_pm"] = saved["bridge_pm"]
        if SPLIT_PCI:
            marker["d3cold"] = saved["d3cold"]
        require(("host_arc" in saved) == performance, "handoff memory profile changed")
        if performance:
            marker["host_arc"] = saved["host_arc"]
    else:
        marker["bridge_pm"] = bridge_power_plan(gpu_bridge_controls())
        if SPLIT_PCI:
            marker["d3cold"] = d3cold_plan()
        if performance:
            marker["host_arc"] = plan_arc()
        fd = os.open(GATE, os.O_WRONLY | os.O_EXCL | os.O_CREAT | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump(marker, f)
    try:
        with image_flock() as verify_image:
            require(
                invoke_client("health").get("gpu_handoff_blocked") is True,
                "router fence did not close",
            )
            if performance:
                print(
                    f"Before model reclaim: MemAvailable {mem_available() / GIB:.2f} GiB.",
                    flush=True,
                )
            reclaim_idle_models()
            if performance:
                print(
                    f"After model reclaim: MemAvailable {mem_available() / GIB:.2f} GiB.",
                    flush=True,
                )
                arc_started = True
                with cancel_memory_on_disconnect():
                    apply_arc_budget(marker["host_arc"], assist=True)
                print(
                    f"After ARC reclaim: ARC {read_arc()['size'] / GIB:.2f} GiB, MemAvailable {mem_available() / GIB:.2f} GiB.",
                    flush=True,
                )
            pm_started = True
            apply_bridge_power(marker["bridge_pm"], hold=True)
            if SPLIT_PCI:
                apply_d3cold_plan(marker["d3cold"], block=True)
                print(
                    "GPU board D3cold blocked for this split handoff only.", flush=True
                )
            print(
                "Holding only the two graphics-board PCIe bridges awake for the handoff.",
                flush=True,
            )
            quit_attempted = True
            quit_niri(endpoint, force=force)
            print("Draining PC audio and the empty router.", flush=True)
            drain_audio()
            ctl("stop", "pc-strata.service")
            no_gpu_users()
            check_model_locks(status())
            verify_image()
            require(
                is_native()
                and virsh("dumpxml", "--inactive", GUEST, readonly=True) == base,
                "device or guest changed",
            )
            assert_bridge_power_held(marker["bridge_pm"])
            if performance:
                require(
                    arc_budget_ready(marker["host_arc"]),
                    "host memory headroom fell after desktop exit; no PCI change",
                )
            if SPLIT_PCI:
                print("Checking PCI config before native detach.", flush=True)
                verify_gpu_config()
                for addr in PCI:
                    change_pci_binding(addr, detach=True)
                print(
                    "Checking PCI config after native detach, before any QEMU start.",
                    flush=True,
                )
                verify_gpu_config()
                if detach_only:
                    assert_guest_stopped()
                    committed = True
                    print(
                        "Both functions parked on VFIO. Windows was not started.",
                        flush=True,
                    )
                    return
            if performance:
                require(
                    arc_budget_ready(marker["host_arc"]),
                    "host memory headroom fell before guest creation; no guest start",
                )
                print(
                    f"Windows performance profile: {len(WINDOWS_CPUS)} pinned vCPUs, {WINDOWS_MEMORY_GIB} GiB RAM; host ARC limited.",
                    flush=True,
                )
            print(
                "Device inventory clear; starting the guest paused for PCI verification.",
                flush=True,
            )
            # Use an already-open private file; no on-disk copy of the guest XML.
            fd = os.memfd_create("pc-win-runtime.xml", os.MFD_CLOEXEC)
            try:
                require(os.write(fd, xml) == len(xml), "short XML write")
                os.lseek(fd, 0, os.SEEK_SET)
                submit_attach(fd, mode="force" if force else "normal", timeout=80)
            finally:
                os.close(fd)
            if performance:
                verify_running(base, split=SPLIT_PCI, performance=True)
            else:
                verify_running(base, split=SPLIT_PCI)
            virsh("resume", GUEST)
            committed = True
            force_pending().unlink()
            print("Windows running; Linux GPU services are gated.", flush=True)
            console_start()
            if windows_control:
                print(
                    "Waiting for Windows boot and the GPU/Sunshine service.", flush=True
                )
                with windows_control_connection(startup=True) as con:
                    print(
                        "KekeVPC ready; requesting AMD GPU enable and Sunshine start.",
                        flush=True,
                    )
                    control_reply(con, "start")
                print(
                    "Windows verified GPU enable and Sunshine service start; verify Moonlight separately.",
                    flush=True,
                )
    finally:
        if not committed and not force_pending().exists():
            try:
                if vm_state() == "shut off" and is_native():
                    if arc_started:
                        restore_arc(marker["host_arc"])
                    if quit_attempted:
                        restore_linux(marker["bridge_pm"], d3cold=marker.get("d3cold"))
                    elif not retained:
                        if pm_started:
                            if SPLIT_PCI:
                                apply_d3cold_plan(marker["d3cold"], block=False)
                            apply_bridge_power(marker["bridge_pm"], hold=False)
                        GATE.unlink()
            except (
                Refused,
                OSError,
                ValueError,
                subprocess.SubprocessError,
                KeyError,
            ) as exc:
                # Do not mask the original failure with a return-path error.
                reason = str(exc) if isinstance(exc, Refused) else type(exc).__name__
                print(
                    f"Automatic return incomplete: {reason}; inspect vpc status.",
                    file=sys.stderr,
                )


def force_pending():
    return GATE.with_name("force-submitted")


def submit_attach(fd, *, mode, timeout):
    # The legacy receipt name also protects ordinary managed attach. A client
    # timeout cannot cancel libvirt once its thread is inside the driver.
    with force_pending().open("x") as receipt:
        receipt.write(f"unverified {mode} libvirt submission\n")
    try:
        virsh(
            "create",
            f"/proc/{os.getpid()}/fd/{fd}",
            "--paused",
            "--validate",
            timeout=timeout,
        )
    except subprocess.TimeoutExpired as exc:
        raise Refused(
            f"{mode} attach timed out; libvirt may still be blocked; do not retry"
        ) from exc


def assert_guest_stopped():
    require(
        vm_state() == "shut off" and not virsh("list", "--name", readonly=True).strip(),
        "will not change PCI bindings while a guest may be active",
    )


def change_pci_binding(addr, *, detach, pre_unbound=False):
    require(addr in PCI, "unapproved PCI device")
    native = PCI[addr][0]
    source, target = (native, "vfio-pci") if detach else ("vfio-pci", native)
    if pre_unbound:
        require(
            not detach and addr == next(iter(PCI)) and unbound_gpu_verified(),
            "unbound GPU has no matching receipt",
        )
        source = None
    assert_guest_stopped()
    require(drivers()[addr] == source, f"{addr}: unexpected source driver")
    action = "nodedev-detach" if detach else "nodedev-reattach"
    node = "pci_" + addr.replace(":", "_").replace(".", "_")
    args = ("--driver", "vfio") if detach else ()
    with force_pending().open("x") as receipt:
        receipt.write(f"unverified {action} {addr}\n")
    print(f"PCI {action} {addr}: {source} → {target}", flush=True)
    try:
        virsh(action, node, *args, timeout=35)
    except subprocess.TimeoutExpired as exc:
        raise Refused(
            f"{action} {addr} unconfirmed; no further PCI changes allowed"
        ) from exc
    require(drivers()[addr] == target, f"{addr}: {action} result unverified")
    force_pending().unlink()
    print(f"PCI {addr}: verified {target}", flush=True)


def unbound_gpu_marker():
    return GATE.with_name("gpu-unbound-verified")


def unbound_gpu_verified():
    p = unbound_gpu_marker()
    return p.exists() and p.read_text() == json.loads(GATE.read_text())["uuid"]


def unprobe_vfio_gpu(
    *, pci=Path("/sys/bus/pci/devices"), vfio=Path("/sys/bus/pci/drivers/vfio-pci")
):
    # No driver_override write and no drivers_probe here. Keeping this action
    # separate identifies whether the hang is already in VFIO remove.
    addr = next(iter(PCI))
    assert_guest_stopped()
    require(set(drivers().values()) == {"vfio-pci"}, "GPU must first be parked on VFIO")
    require(not unbound_gpu_marker().exists(), "an unbind is already recorded")
    path = pci / addr / "driver"
    require(
        path.resolve(strict=True) == vfio.resolve(strict=True),
        "unexpected GPU driver link",
    )
    uuid = json.loads(GATE.read_text())["uuid"]
    with force_pending().open("x") as receipt:
        receipt.write(f"unverified bare VFIO unbind {addr}\n")
    print(f"PCI {addr}: entering VFIO unbind, no native probe requested.", flush=True)
    (path / "unbind").write_text(addr + "\n")
    bound = drivers()
    require(
        bound[addr] is None and all(bound[a] == "vfio-pci" for a in PCI if a != addr),
        "bare VFIO unbind result unverified",
    )
    with unbound_gpu_marker().open("x") as proof:
        proof.write(uuid)
    force_pending().unlink()
    print(
        f"PCI {addr}: VFIO unbind completed; GPU is unbound. Native probe has not run.",
        flush=True,
    )


def finish_split_pci_return(bridge_pm, *, d3cold=None, park, unprobe=False):
    assert_bridge_power_held(bridge_pm)
    require(d3cold is not None, "no D3cold policy receipt for split return")
    assert_d3cold_blocked()
    no_gpu_users()
    print(
        "Checking PCI config with guest shut off, before any return action.", flush=True
    )
    verify_gpu_config()
    if unprobe:
        unprobe_vfio_gpu()
        print(
            "Checking PCI config after VFIO unbind, before any native probe.",
            flush=True,
        )
        verify_gpu_config()
        return
    bound = drivers()
    gpu = next(iter(PCI))
    known_unbound = bound[gpu] is None and unbound_gpu_verified()
    require(
        all(
            bound[addr] in ("vfio-pci", native) or (addr == gpu and known_unbound)
            for addr, (native, _) in PCI.items()
        ),
        "unexpected split-return PCI state; no reattach attempted",
    )
    if park:
        require(
            set(bound.values()) == {"vfio-pci"}, "expected both devices parked on VFIO"
        )
        print(
            "Windows and console are off; GPU and audio remain on VFIO. Use vpc get to reattach.",
            flush=True,
        )
        return
    for addr in PCI:
        if bound[addr] == "vfio-pci" or (addr == gpu and known_unbound):
            assert_bridge_power_held(bridge_pm)
            assert_d3cold_blocked()
            if addr == gpu:
                require(
                    known_unbound,
                    "split trial requires get --unprobe before probing amdgpu",
                )
                require_gpu_d0()
            change_pci_binding(addr, detach=False, pre_unbound=bound[addr] is None)
    restore_linux(bridge_pm, d3cold=d3cold)


def assert_desktop_kernel_progress(pid, *, proc=Path("/proc")):
    if pid == "0":
        return False  # The user unit has no running compositor.
    require(pid.isdecimal() and int(pid) > 1, "cannot identify compositor before force")
    tasks = proc / pid / "task"
    try:
        entries = list(tasks.iterdir())
    except FileNotFoundError as exc:
        raise Refused("compositor changed before force; recheck status") from exc
    require(entries, "no compositor threads observed before force")
    observed = False
    stopped = False
    for thread in entries:
        try:
            row = (thread / "stat").read_text()
        except FileNotFoundError:
            continue
        fields = row.rpartition(") ")[2].split()
        require(fields, "cannot read compositor thread state")
        observed = True
        stopped |= fields[0] == "T"
        require(
            fields[0] != "D",
            f"compositor thread {thread.name} is in uninterruptible kernel sleep; no forced detach submitted",
        )
    require(observed, "compositor changed before force; recheck status")
    return stopped


def force_drop():
    drop(force=True)


def recover_force_receipt():
    require(GATE.exists(), "missing handoff gate")
    require(
        force_pending().read_text()
        in (
            "unverified normal libvirt submission\n",
            "unverified force libvirt submission\n",
            "unverified libvirt submission\n",
        ),
        "unverified standalone PCI change; no automatic recovery",
    )
    state = vm_state()  # A timeout is not proof of shutdown.
    require(
        state == "running",
        "unverified force submission; no proven running guest to shut down",
    )
    base = virsh("dumpxml", "--inactive", GUEST, readonly=True)
    marker = json.loads(GATE.read_text())
    require(
        ET.fromstring(base).findtext("uuid") == marker["uuid"], "guest identity changed"
    )
    verify_running(base, expected_state="running", split=marker.get("split_pci", False))
    force_pending().unlink()


def get_gpu(*, force=False, park=False, unprobe=False):
    if force_pending().exists():
        require(force, "previous force submission unverified; no automatic recovery")
        recover_force_receipt()
    if not GATE.exists():
        require(not (park or unprobe), "no split PCI handoff")
        require(
            is_native(),
            "no owned handoff; refusing to change guest",
        )
        print("GPU already belongs to Linux.")
        return
    marker = json.loads(GATE.read_text())
    split = marker.get("split_pci", False)
    require(not (park or unprobe) or split, "diagnostic requires a split PCI handoff")
    doc = ET.fromstring(virsh("dumpxml", GUEST, readonly=True))
    require(doc.findtext("uuid") == marker["uuid"], "guest identity changed")
    state = vm_state()
    require(
        not unprobe or state == "shut off", "use get --park before unbinding the GPU"
    )
    if state == "paused":
        # A failed paused boot has not entered the OS. Leave it untouched for
        # inspection rather than forcing power off or resuming unverified PCI.
        raise Refused("guest remains paused; inspect the failed start before recovery")
    if state in ("running", "in shutdown"):
        require(
            set(drivers().values()) == {"vfio-pci"}, "unexpected guest driver state"
        )
        require(
            "bridge_pm" in marker,
            "no GPU bridge power receipt; refusing automatic managed teardown",
        )
        assert_bridge_power_held(marker["bridge_pm"])
        if split:
            verify_runtime_xml(
                virsh("dumpxml", "--inactive", GUEST, readonly=True), split=True
            )
    automated = marker.get("windows_control") is True
    if state == "running":
        require(automated, "no Windows GPU disable channel; refusing ACPI shutdown")
        submitted = GATE.with_name("windows-shutdown-submitted")
        require(
            not submitted.exists(),
            "Windows shutdown already submitted; inspect, do not repeat",
        )
        with windows_control_connection() as con:
            # Even after a failed drop or manual enable, require a fresh disable
            # acknowledgement on this connection before requesting shutdown.
            print("Requesting Sunshine stop and AMD GPU disable.", flush=True)
            ident = secrets.token_hex(16)
            control_reply(con, "prepare", ident)
            print(
                "Windows verified AMD GPU disabled; requesting normal shutdown.",
                flush=True,
            )
            with submitted.open("x") as receipt:
                receipt.write(ident)
            control_reply(con, "shutdown", ident)
        wait_for(
            lambda: vm_state() == "shut off",
            150,
            "Windows shutdown did not complete; no force-off or PCI probe sent",
        )
    else:
        require(
            state == "shut off",
            "Windows is transitioning; no fallback ACPI or PCI probe sent",
        )
    if "host_arc" in marker:
        restore_arc(marker["host_arc"])
    if split:
        console_stop()
        if (
            automated
            and not (park or unprobe)
            and not unbound_gpu_verified()
            and not is_native()
        ):
            finish_split_pci_return(
                marker["bridge_pm"],
                d3cold=marker.get("d3cold"),
                park=False,
                unprobe=True,
            )
        finish_split_pci_return(
            marker["bridge_pm"], d3cold=marker.get("d3cold"), park=park, unprobe=unprobe
        )
        return
    try:
        console_stop()
    finally:
        restore_linux(marker.get("bridge_pm"))


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    actions = {
        "start": start_vga,
        "stop": stop_vga,
        "drop": drop,
        "get": get_gpu,
        "reserve-boot-usb": reserve_boot_usb,  # systemd only; not exposed by vpc
    }
    cli.add_argument("action", choices=(*actions, "router", "image-lock"))
    cli.add_argument("client_args", nargs="*")
    cli.add_argument("--headless", action="store_true", help="legacy alias for get")
    cli.add_argument(
        "--park",
        action="store_true",
        help="split trial only: shut down Windows and keep the GPU on VFIO",
    )
    cli.add_argument(
        "--unprobe",
        action="store_true",
        help="split trial only: unbind the parked GPU without probing amdgpu",
    )
    cli.add_argument(
        "--detach-only",
        action="store_true",
        help="split trial only: park on VFIO without starting Windows",
    )
    cli.add_argument("--force", action="store_true")
    args = cli.parse_args()
    require(not args.headless or args.action == "get", "--headless requires get")
    require(
        not args.force or args.action in ("drop", "get"), "--force requires drop or get"
    )
    require(
        not (args.headless and args.force),
        "--headless and --force cannot be combined",
    )
    require(
        not (args.park or args.unprobe)
        or (
            SPLIT_PCI
            and args.action == "get"
            and not args.force
            and not args.headless
            and not (args.park and args.unprobe)
        ),
        "--park/--unprobe require a split PCI trial and plain get",
    )
    require(
        not args.detach_only
        or (SPLIT_PCI and args.action == "drop" and not args.force),
        "--detach-only requires a split PCI trial and plain drop",
    )
    require(os.uname().nodename == "pc", "wrong host")
    if args.action == "router":
        client(*args.client_args)
    elif args.action == "image-lock":
        image_lock()
    else:
        require(
            os.getuid() == os.geteuid() == 0
            and sys.flags.isolated
            and sys.flags.no_site,
            "run the installed service as root",
        )
        source = Path(__file__).resolve(strict=True)
        require(
            source.is_relative_to("/nix/store") and source.stat().st_uid == 0,
            "only the installed controller is supported",
        )
        os.umask(0o022)
        GATE.parent.mkdir(mode=0o755, exist_ok=True)
        st = GATE.parent.lstat()
        require(
            st.st_uid == 0 and stat.S_ISDIR(st.st_mode) and not st.st_mode & 0o022,
            "unsafe transaction directory",
        )
        fd = os.open(
            GATE.parent / "mutex",
            os.O_RDWR | os.O_CREAT | os.O_CLOEXEC | os.O_NOFOLLOW,
            0o600,
        )
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            require(not args.client_args, "unexpected arguments")
            if args.action == "get":
                get_gpu(force=args.force, park=args.park, unprobe=args.unprobe)
            elif args.action == "drop" and args.force:
                force_drop()
            elif args.detach_only:
                drop(detach_only=True)
            else:
                actions[args.action]()
        finally:
            os.close(fd)


if __name__ == "__main__":
    try:
        main()
    except (
        Refused,
        OSError,
        ValueError,
        subprocess.SubprocessError,
        AttributeError,
        KeyError,
    ) as exc:
        # Don't print XML, user state, stream data, paths from a subprocess or credentials.
        reason = str(exc) if isinstance(exc, Refused) else type(exc).__name__
        print(f"GPU handoff stopped: {reason}", file=sys.stderr)
        sys.exit(1)

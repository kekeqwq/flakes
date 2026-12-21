"""Read-only PC inventory. A point-in-time observation, never permission to detach."""

import argparse
import http.client
import json
import os
import pwd
import re
import stat
import subprocess
from pathlib import Path

PCI = Path("/sys/bus/pci/devices")
GPU = PCI / "0000:0c:00.0"
AUDIO = PCI / "0000:0c:00.1"
USB = PCI / "0000:0e:00.3"
DISK = Path("/dev/zvol/pcpool/vm/windows")
HANDOFF_GATE = Path("@handoffGate@")
CATALOG = Path(__file__).parent / "../../System/Common/pi-pc-models.json"
MODELS = frozenset(json.loads(CATALOG.read_text()).values())


def read(path):
    try:
        return path.read_text().strip()
    except OSError:
        return None


def observe(fn, *args):
    try:
        return fn(*args)
    except (
        OSError,
        subprocess.SubprocessError,
        http.client.HTTPException,
        ValueError,
        TypeError,
        KeyError,
        AttributeError,
    ):
        return None


def command(cmd, *args):
    if os.geteuid() == 0:
        raise RuntimeError("external queries must run unprivileged")
    return subprocess.check_output(
        ["/run/current-system/sw/bin/" + cmd, *args],
        stderr=subprocess.DEVNULL,
        timeout=4,
        text=True,
    ).strip()


def usb_inventory(controller):
    # Only report the controller boundary. Don't inspect or select peripherals.
    driver = (
        (controller / "driver").resolve().name
        if (controller / "driver").exists()
        else None
    )
    return {
        "driver": driver,
        "root_hubs": sorted(p.name for p in controller.glob("usb[0-9]*"))
        if driver == "xhci_hcd"
        else None,
    }


def hardware():
    devices = {}
    nodes = {Path("/dev/kfd"), DISK.resolve()}
    for p in (GPU, AUDIO, USB):
        group = p / "iommu_group"
        devices[p.name] = {
            "id": [
                read(p / x)
                for x in ("vendor", "device", "subsystem_vendor", "subsystem_device")
            ],
            "driver": (p / "driver").resolve().name
            if (p / "driver").exists()
            else None,
            "group": group.resolve().name if group.exists() else None,
            "members": sorted(d.name for d in (group / "devices").glob("*")),
            "reset": read(p / "reset_method"),
        }
        if group.exists():
            nodes.add(Path("/dev/vfio") / group.resolve().name)
            nodes.update(
                Path("/dev/vfio/devices") / d.name
                for d in (p / "vfio-dev").glob("vfio*")
            )
    parent = GPU.resolve().parent
    devices["bus"] = {
        "upstream": parent.name,
        "children": sorted(p.name for p in parent.glob("????:??:??.?"))
        if GPU.exists()
        else None,
    }
    devices["usb"] = {p.name: usb_inventory(p) for p in (USB, PCI / "0000:02:00.0")}
    for subsystem, prefix, owner in [
        ("drm", "dri", GPU),
        ("graphics", "", GPU),
        ("sound", "snd", AUDIO),
    ]:
        for p in (Path("/sys/class") / subsystem).iterdir():
            if p.resolve().is_relative_to(owner.resolve()) and (p / "dev").exists():
                nodes.add(Path("/dev") / prefix / p.name)
    devices["display"] = {
        x.name: read(x / "status")
        for x in (GPU / "drm").glob("card*/card*-*")
        if (x / "status").exists()
    }
    devices["enabled_outputs"] = sorted(
        x.name
        for x in (GPU / "drm").glob("card*/card*-*")
        if read(x / "enabled") == "enabled"
    )
    devices["vram_bytes"] = read(GPU / "mem_info_vram_used")
    devices["vt"] = {
        p.name: [read(p / "name"), read(p / "bind")]
        for p in Path("/sys/class/vtconsole").glob("vtcon*")
    }
    return devices, sorted(str(n) for n in nodes if n.exists())


def processes(nodes):
    # No cmdlines, environments or terminal contents. Match only known device paths.
    holders, known, skipped = {}, [], 0
    for proc in Path("/proc").iterdir():
        if not proc.name.isdecimal():
            continue
        try:
            comm = (proc / "comm").read_bytes().decode("ascii", "replace").strip()
            label = proc.name + ":" + re.sub(r"[^a-zA-Z0-9_.+-]", "?", comm)
            if comm.startswith(
                (
                    "swaylock",
                    "screen-lock",
                    "swtpm",
                    "qemu-system",
                    ".qemu-system",
                    "strata",
                    "llama-server",
                )
            ):
                known.append(label)
            for fd in (proc / "fd").iterdir():
                try:
                    path = os.readlink(fd)
                except (FileNotFoundError, ProcessLookupError):
                    continue
                if path in nodes:
                    holders.setdefault(path, set()).add(label)
        except (FileNotFoundError, ProcessLookupError):
            continue
        except OSError:
            skipped += 1
    return {
        "scope": "system" if os.geteuid() == 0 else "user",
        "skipped": skipped,
        "relevant": sorted(known),
        "open_fds": {k: sorted(v) for k, v in sorted(holders.items())},
    }


def flock_state(path, table):
    # A marker can outlive its owner. Inspect kernel locks, never compete for one.
    if table is None:
        return "unknown"
    try:
        st = path.lstat()
    except FileNotFoundError:
        return "absent"
    except OSError:
        return "unknown"
    if not stat.S_ISREG(st.st_mode):
        return "unknown"
    key = f"{os.major(st.st_dev):02x}:{os.minor(st.st_dev):02x}:{st.st_ino}"
    for line in table.splitlines():
        fields = line.split()
        if len(fields) >= 6 and fields[1] == "FLOCK" and fields[5] == key:
            return "held"
    return "free"


def jobs(home, runtime):
    share = home / ".local/share"
    paths = {
        "screen": runtime / "screen-lock.lock",
        "image": share / "pc-qwen-image/.generate.lock",
        "image_download": share / "pc-qwen-image/models/.download.lock",
        "chat_download": share / "pc-llama/models/.download.lock",
        "prepare": share / "pc-strata/engine-0.1.79/.prepare.lock",
        "spare": home / ".local/state/pc-live-gpu/spare/.fetch-lock",
    }
    table = read(Path("/proc/locks"))
    return {name: flock_state(path, table) for name, path in paths.items()}


def screen_state(hint, flock, procs):
    if (
        hint == "yes"
        or flock == "held"
        or any(
            p.split(":", 1)[1].startswith(("swaylock", "screen-lock")) for p in procs
        )
    ):
        return "locked or locking"
    if hint == "no" and flock in ("absent", "free"):
        return "no lock observed"
    return "unknown"


def router(path):
    conn = http.client.HTTPConnection("127.0.0.1", 9931, timeout=2)
    try:
        conn.request("GET", path)
        res = conn.getresponse()
        if res.status != 200:
            raise ValueError("model router unavailable")
        return json.loads(res.read(65536))
    finally:
        conn.close()


def chat(get=router):
    def states():
        catalog = get("/models")["data"]
        models = {m["id"]: m["status"]["value"] for m in catalog}
        if len(catalog) != len(MODELS) or set(models) != MODELS:
            raise ValueError("unexpected PC model catalog")
        return models

    before = states()
    slots = get("/slots")
    if before != states() or not before or not isinstance(slots, list):
        return None
    loaded = list(before.values()).count("loaded")
    if loaded > 1 or any(v not in ("loaded", "unloaded") for v in before.values()):
        state = "transition"
    elif any(isinstance(s, dict) and s.get("is_processing") is True for s in slots):
        state = "busy"
    elif loaded != len(slots) or any(
        not isinstance(s, dict) or s.get("is_processing") is not False for s in slots
    ):
        state = "unknown"
    else:
        state = "idle" if loaded else "unloaded"
    return {"models": before, "worker": state}


def sunshine():
    # The process can be active yet stuck probing the portal. Do not report
    # server IDs, pairing information or other fields from serverinfo.
    conn = http.client.HTTPConnection("127.0.0.1", 47989, timeout=2)
    try:
        conn.request("GET", "/serverinfo")
        res = conn.getresponse()
        return res.status == 200 and b"<hostname>pc</hostname>" in res.read(16384)
    except ConnectionRefusedError:
        return False
    finally:
        conn.close()


def network():
    ts = json.loads(command("tailscale", "status", "--json"))
    bridge = Path("/sys/class/net/br0")
    return {
        "bridge": read(bridge / "operstate"),
        "ports": sorted(p.name for p in (bridge / "brif").iterdir()),
        "enp9s0_forwarding": read(bridge / "brif/enp9s0/state") == "3",
        "default": [
            x.get("dev")
            for x in json.loads(command("ip", "-j", "-4", "route", "show", "default"))
        ],
        "tailscale": ts["BackendState"],
        "online": ts["Self"]["Online"],
    }


def unit(name, user=False):
    return command(
        "systemctl",
        "--user" if user else "--system",
        "show",
        "-p",
        "ActiveState",
        "--value",
        name + ".service",
    )


def handoff_markers(gate):
    # Only expose root-owned markers' presence, never their contents. Independent
    # of libvirt so a wedged RPC cannot hide a pending kernel operation.
    def present(path):
        try:
            info = path.lstat()
        except FileNotFoundError:
            return False
        except OSError:
            return None
        return True if info.st_uid == 0 and stat.S_ISREG(info.st_mode) else None

    return {
        "linux_gpu_blocked": present(gate),
        "force_submission_unverified": present(gate.with_name("force-submitted")),
    }


def report():
    if os.uname().nodename != "pc":
        raise SystemExit("gpu-status: only for pc")
    account = pwd.getpwnam("keke")
    if os.getuid() not in (0, account.pw_uid):
        raise SystemExit("gpu-status: run as keke or root")
    devices, nodes = hardware()
    procs = processes(nodes)
    # Privilege is useful only for /proc/*/fd. Drop it before consulting user state,
    # the HTTP router, D-Bus, or any external tools (including read-only virsh).
    if os.geteuid() == 0:
        os.setgroups([])
        os.setgid(account.pw_gid)
        os.setuid(account.pw_uid)
    runtime = Path("/run/user") / str(account.pw_uid)
    os.environ.clear()
    os.environ.update(
        LC_ALL="C",
        PATH="/run/current-system/sw/bin",
        HOME=account.pw_dir,
        XDG_RUNTIME_DIR=str(runtime),
    )
    locks = jobs(Path(account.pw_dir), runtime)
    session = observe(
        command, "loginctl", "show-seat", "seat0", "-p", "ActiveSession", "--value"
    )
    hint = (
        observe(
            command, "loginctl", "show-session", session, "-p", "LockedHint", "--value"
        )
        if session
        else None
    )
    services = {
        n: observe(unit, n)
        for n in ("sshd", "tailscaled", "NetworkManager", "pc-strata")
    }
    services.update(
        {
            n: observe(unit, n, True)
            for n in ("niri", "sunshine", "rex", "hezu-surge-ios")
        }
    )
    return {
        "hardware": devices,
        "nodes": nodes,
        "processes": procs,
        "lock": {
            "seat0_hint": hint,
            "state": screen_state(hint, locks["screen"], procs["relevant"]),
        },
        "flocks": locks,
        "chat": observe(chat),
        "handoff": handoff_markers(HANDOFF_GATE),
        "pc-win": observe(
            command,
            "virsh",
            "-r",
            "-c",
            "qemu:///system",
            "domstate",
            "pc-win",
            "--reason",
        ),
        "services": services,
        "sunshine_serverinfo": observe(sunshine),
        "network": observe(network),
    }


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--json", action="store_true")
    args = cli.parse_args()
    info = report()
    if args.json:
        print(json.dumps(info, ensure_ascii=True))
        return
    print("PC snapshot only. null = unknown. No switching or authorization.")
    for name, section in info.items():
        if name == "hardware":
            for key, item in section.items():
                print(f"{key}: {json.dumps(item)}")
        else:
            print(f"{name}: {json.dumps(section)}")
    if info["processes"]["scope"] != "system" or info["processes"]["skipped"]:
        print(
            "Partial process visibility. sudo gpu-status can inspect other users’ device FDs."
        )


if __name__ == "__main__":
    main()

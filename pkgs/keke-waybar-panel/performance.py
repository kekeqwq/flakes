"""Read-only Linux performance counters for Waybar and its popup."""

import json
import os
import re
from pathlib import Path


def read(path):
    try:
        return path.read_text().strip()
    except OSError:
        return ""


def number(path):
    try:
        return int(read(path))
    except ValueError:
        return None


def temperature(thermal, pattern):
    matches = []
    for zone in sorted(thermal.glob("thermal_zone*")):
        name = read(zone / "type")
        if not re.fullmatch(pattern, name):
            continue
        value = number(zone / "temp")
        if value is not None and -40000 <= value <= 150000:
            matches.append((value, name))
    return max(matches, default=(None, ""))


def cpu_ticks(proc):
    lines = read(proc / "stat").splitlines()
    if not lines or not lines[0].startswith("cpu "):
        return None
    try:
        # guest and guest_nice are already included in user and nice.
        fields = [int(value) for value in lines[0].split()[1:9]]
        return sum(fields), fields[3] + fields[4]
    except (ValueError, IndexError):
        return None


def utilization(before, after):
    if before is None or after is None:
        return None
    total, idle = (a - b for b, a in zip(before, after))
    return 100 * (total - idle) / total if total > 0 and 0 <= idle <= total else None


def policies(sysfs):
    thermal = sysfs / "class/thermal"
    cooling = {}
    for device in sorted(thermal.glob("cooling_device*")):
        name = read(device / "type")
        if name.startswith("cpufreq-"):
            cooling[name] = (number(device / "cur_state"), number(device / "max_state"))
    for policy in sorted((sysfs / "devices/system/cpu/cpufreq").glob("policy[0-9]*"),
                         key=lambda path: int(path.name.removeprefix("policy"))):
        current = number(policy / "scaling_cur_freq")
        limit = number(policy / "scaling_max_freq")
        state, maximum = cooling.get("cpufreq-cpu" + policy.name.removeprefix("policy"), (None, None))
        yield policy.name, current, limit, state, maximum


def celsius(value):
    return "—" if value is None else f"{value / 1000:.1f}°C"


def thermal_band(value):
    if value is None:
        return "unavailable"
    if value >= 80000:
        return "hot"
    if value >= 70000:
        return "warm"
    if value >= 65000:
        return "rising"
    return "normal"


def bar(thermal, pattern):
    value, _ = temperature(thermal, pattern)
    band = thermal_band(value)
    return json.dumps({"text": celsius(value), "class": band, "alt": band})


if __name__ == "__main__":
    print(bar(Path("/sys/class/thermal"), os.environ["KEKE_PANEL_THERMAL_PATTERN"]))

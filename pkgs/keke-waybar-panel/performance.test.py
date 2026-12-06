import importlib.util
import json
import sys
import tempfile
from pathlib import Path

spec = importlib.util.spec_from_file_location("performance", sys.argv[1])
perf = importlib.util.module_from_spec(spec)
spec.loader.exec_module(perf)

with tempfile.TemporaryDirectory() as directory:
    root = Path(directory)

    def put(path, text):
        path = root / path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(str(text))

    pattern = r"cpu[0-9].*-thermal|cpuss[0-9].*-thermal"
    for i, (name, value) in enumerate([
        ("cpu0-1-top-thermal", 53100), ("cpuss2-top-thermal", 68100),
        ("battery", 80000), ("cpu1-1-btm-thermal", "not readable"),
        ("cpu1-2-btm-thermal", 2147483647),
    ]):
        put(f"class/thermal/thermal_zone{i}/type", name)
        put(f"class/thermal/thermal_zone{i}/temp", value)
    thermal = root / "class/thermal"
    assert perf.temperature(thermal, pattern) == (68100, "cpuss2-top-thermal")
    assert json.loads(perf.bar(thermal, pattern)) == {"text": "68.1°C", "class": "rising", "alt": "rising"}
    assert json.loads(perf.bar(thermal, "absent")) == {"text": "—", "class": "unavailable", "alt": "unavailable"}
    for value, band in [(64999, "normal"), (65000, "rising"), (69999, "rising"),
                        (70000, "warm"), (79999, "warm"), (80000, "hot")]:
        put("class/thermal/thermal_zone1/temp", value)
        data = json.loads(perf.bar(thermal, pattern))
        assert data["class"] == data["alt"] == band

    put("proc/stat", "cpu 40 0 10 35 5 0 0 10 55 0\n")
    a = perf.cpu_ticks(root / "proc")
    assert a == (100, 40)
    assert perf.utilization(a, (200, 65)) == 75
    assert perf.utilization(a, a) is None
    assert perf.utilization(a, (90, 20)) is None
    assert perf.utilization(None, a) is None

    for key, value in {"type": "cpufreq-cpu8", "cur_state": 13, "max_state": 13}.items():
        put(f"class/thermal/cooling_device55/{key}", value)
    for key in ("scaling_cur_freq", "scaling_max_freq"):
        put(f"devices/system/cpu/cpufreq/policy8/{key}", 710400)
    assert list(perf.policies(root)) == [("policy8", 710400, 710400, 13, 13)]

print("Waybar performance: sensor selection, missing data, CPU deltas and cooling policy PASS")

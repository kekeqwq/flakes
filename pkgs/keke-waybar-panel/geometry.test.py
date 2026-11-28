import runpy
import sys

geometry = runpy.run_path(sys.argv[1])
place = geometry["placement"]
select_monitor = geometry["monitor_index"]
assert place(1920, 1080, 340, 400, 960, "clock") == (790, 66)
assert place(1920, 1080, 340, 400, 940, "clock") == (790, 66)
assert place(1920, 1080, 340, 400, 1500, "audio") == (1330, 66)
assert place(1920, 1080, 340, 400, 1910, "network") == (1564, 66)
assert place(1920, 1080, 340, 400, 5, "brightness") == (16, 66)
assert place(1280, 800, 340, 400, 640, "clock") == (470, 66)
assert place(800, 480, 340, 430, 790, "bluetooth") == (444, 34)
outputs = {"eDP-1": {"logical": {"x": 0, "y": 0, "width": 1440, "height": 960}}}
internal, external = (0, 0, 1440, 960), (1440, 0, 1920, 1080)
assert select_monitor(outputs, "eDP-1", [external, internal]) == 1
assert select_monitor(outputs, "eDP-1", [internal]) == 0
assert select_monitor(outputs, "eDP-1", [internal, internal]) is None
assert select_monitor(outputs, "DP-2", [internal]) is None
assert select_monitor({"eDP-1": {"logical": None}}, "eDP-1", [internal]) is None
print("popup geometry: placement and touch monitor selection PASS")

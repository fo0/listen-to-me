"""TEMPORARY (#534): python drive.py <lane> [head|base]"""
import importlib, json, os, sys
from pathlib import Path

HERE = Path(__file__).parent.resolve(); sys.path.insert(0, str(HERE))
import rig  # noqa: E402

for line in (HERE / "plan.txt").read_text().splitlines():
    if line.startswith("only:"):
        os.environ.setdefault("LTM_ONLY", line[5:].strip())
lane, label = sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else "head"
src = rig.ROOT / "src" if label == "head" else Path(os.environ["LTM_BASE"]) / "src"
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
rig.OUT.mkdir(parents=True, exist_ok=True)
importlib.import_module("lane_" + lane)
# The cases of another lane come along with its helpers.
rig.CASES[:] = [c for c in rig.CASES if c[1].__module__ == "lane_" + lane]
if label == "base":  # only what did not pass with the fixes
    done = rig.OUT / f"results-{lane}-head.json"
    passed = {x[2] for x in json.loads(done.read_text(encoding="utf-8")) if x[0] == "PASS"} if done.exists() else set()
    rig.CASES[:] = [c for c in rig.CASES if c[0] not in passed]
import ctypes  # noqa: E402
import struct  # noqa: E402

import winaudio as A  # noqa: E402

mode = ctypes.create_string_buffer(220); struct.pack_into("<H", mode, 68, 220)  # DEVMODEW
if ctypes.windll.user32.EnumDisplaySettingsW(None, -1, mode):
    struct.pack_into("<I", mode, 72, 0x180000); struct.pack_into("<II", mode, 172, 1920, 1080)
    print("1920x1080:", ctypes.windll.user32.ChangeDisplaySettingsW(mode, 0), [ctypes.windll.user32.GetSystemMetrics(i) for i in (0, 1)])

for hint in ("VB-Audio Virtual Cable", "Hi-Fi"):
    for i in A.pnp(hint):
        A.pnp_set(i, True)
print("default microphone", A.set_default_by("CABLE Output"), "default output", A.set_default_by("CABLE Input", "render"), A.defaults(), flush=True)
rig.run(lane, label, lambda name: rig.Rig(name, src))

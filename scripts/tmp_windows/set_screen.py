"""TEMPORARY (#573, #574): resolution and scaling of the Windows desktop.

Usage: set_screen.py <width> <height> <scale, for example 1.5>. The scaling goes
through the call the Settings app uses itself; without a sign-out in between
there is no other way."""
import ctypes
import struct
import sys
import time

u32 = ctypes.WinDLL("user32", use_last_error=True)
u32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
width, height, percent = int(sys.argv[1]), int(sys.argv[2]), round(float(sys.argv[3]) * 100)
STEPS = [100, 125, 150, 175, 200, 225, 250, 300, 350, 400, 450, 500]


def resolution():
    mode = ctypes.create_string_buffer(220)
    struct.pack_into("<H", mode, 68, 220)
    if not u32.EnumDisplaySettingsW(None, -1, mode):
        return "no current mode"
    struct.pack_into("<I", mode, 72, 0x180000)
    struct.pack_into("<II", mode, 172, width, height)
    return u32.ChangeDisplaySettingsW(mode, 0)


def scaling():
    paths, modes = ctypes.c_uint32(), ctypes.c_uint32()
    code = u32.GetDisplayConfigBufferSizes(2, ctypes.byref(paths), ctypes.byref(modes))
    if code or not paths.value:
        return f"no display configuration ({code})"
    path = ctypes.create_string_buffer(72 * paths.value)
    mode = ctypes.create_string_buffer(64 * modes.value)
    code = u32.QueryDisplayConfig(2, ctypes.byref(paths), path, ctypes.byref(modes), mode, None)
    if code:
        return f"QueryDisplayConfig said {code}"
    source = path.raw[:12]  # adapter and id of the first screen
    asked = ctypes.create_string_buffer(struct.pack("<iI", -3, 32) + source + bytes(12), 32)
    code = u32.DisplayConfigGetDeviceInfo(asked)
    if code:
        return f"the scaling cannot be read ({code})"
    low, now, high = struct.unpack_from("<iii", asked, 20)
    want = STEPS.index(percent) - abs(low)
    if not low <= want <= high:
        return f"{percent} % is not offered: {low} {now} {high}"
    told = ctypes.create_string_buffer(struct.pack("<iI", -4, 24) + source + struct.pack("<i", want), 24)
    code = u32.DisplayConfigSetDeviceInfo(told)
    return "set" if not code else f"refused ({code})"


class Rect(ctypes.Structure):
    _fields_ = [(n, ctypes.c_long) for n in ("left", "top", "right", "bottom")]


first = resolution()
time.sleep(1.0)
second = scaling()
time.sleep(2.5)
dpi = ctypes.c_uint()
monitor = ctypes.c_void_p(u32.MonitorFromWindow(ctypes.c_void_p(u32.GetDesktopWindow()), 1))
ctypes.WinDLL("shcore").GetDpiForMonitor(monitor, 0, ctypes.byref(dpi), ctypes.byref(ctypes.c_uint()))
work = Rect()
u32.SystemParametersInfoW(0x30, 0, ctypes.byref(work), 0)
size = [u32.GetSystemMetrics(i) for i in (0, 1)]
good = size == [width, height] and dpi.value == round(96 * percent / 100)
print("SCREEN", size, f"{dpi.value} dpi", "above the taskbar:", work.bottom, "| resolution", first, "| scaling", second, "| as asked" if good else "| NOT as asked", flush=True)
sys.exit(0 if good else 3)

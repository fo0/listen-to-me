"""TEMPORARY (#534): the self-test on a small and on a large screen."""
import os, subprocess, sys, time
from pathlib import Path

import winkeys as K

if sys.argv[1] == "checks":
    import listen_to_me.selftest as S
    from PySide6.QtWidgets import QApplication, QWidget
    app = QApplication.instance() or QApplication([]); w = QWidget(); w.resize(320, 3000); w.show()
    for _ in range(20):
        app.processEvents()
    print("   a window asked for 320x3000 is", w.width(), "x", w.height(), "on", app.primaryScreen().size().toTuple()); w.close()
    try:
        S._selectable_hint_in_a_form_comes_to_rest(); print("   selectable hint - OK", flush=True)
    except AssertionError as exc:
        print("   selectable hint - FAIL", exc, flush=True)
    sys.exit()

def report(what, code, t, lines):
    print(what, "exit code", code, f"{time.time() - t:.0f} s,", sum(x.startswith("OK ") for x in lines), "OK,", [x for x in lines if x.startswith(("FAIL", "RESULT")) or "Windows names" in x or "PortAudio supports" in x or "Windows reports" in x], flush=True)
    for i, x in enumerate(lines):
        if x.startswith("FAIL"):
            print("\n".join("   " + y for y in lines[i:i + 12]), flush=True)


print("=== screen", K.screen(1024, 768), "in front:", K.fronts(1), flush=True)
if sys.argv[1] == "src":
    env = {**os.environ, "PYTHONUTF8": "1", "PYTHONPATH": f"src{os.pathsep}{Path(__file__).parent}"}; subprocess.run([sys.executable, __file__, "checks"], env=env)
    for front in ("as it is", "the taskbar"):
        if front == "the taskbar":
            K.click(4, 760); time.sleep(1)
        print("in front:", K.fronts(1), flush=True); t = time.time(); q = subprocess.run([sys.executable, "-c", "import sys; from listen_to_me.selftest import gui_smoke; sys.exit(gui_smoke())"], env=env, capture_output=True, text=True, encoding="utf-8", errors="replace", creationflags=0x08000000)
        report(f"gui_smoke, {front} in front:", q.returncode, t, (q.stdout + q.stderr).splitlines()); print("in front after it:", K.fronts(1), flush=True)
else:
    log = Path(os.environ["TEMP"]) / "listen-to-me-selftest.log"; log.unlink(missing_ok=True); t = time.time(); q = subprocess.run([sys.argv[1], "--selftest"]); report("exe --selftest, with sound devices:", q.returncode, t, log.read_text(encoding="utf-8", errors="replace").splitlines())

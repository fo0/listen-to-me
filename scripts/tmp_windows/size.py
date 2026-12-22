"""TEMPORARY (#534): the self-test on a small and on a large screen."""
import inspect, os, subprocess, sys, time
from pathlib import Path

import winkeys as K

if sys.argv[1] == "checks":
    import listen_to_me.selftest as S
    from PySide6.QtWidgets import QApplication, QWidget
    app = QApplication.instance() or QApplication([]); w = QWidget(); w.resize(320, 3000); w.show()
    for _ in range(20):
        app.processEvents()
    print("   a window asked for 320x3000 is", w.width(), "x", w.height(), "on", app.primaryScreen().size().toTuple()); w.close()
    src = inspect.getsource(S._selectable_hint_in_a_form_comes_to_rest)
    host = src.replace("top, text = QWidget(), ", "host = QWidget(); host.resize(700, 400); top, text = QWidget(host), ").replace('"first shown": top.show,', '"first shown": host.show,').replace("top.close()", "host.close()").replace("top.deleteLater()", "host.deleteLater()")
    for name, code in {"as it is": src, "text * 4 instead of * 9": src.replace("text * 9", "text * 4"), "in a host window": host}.items():
        exec(compile(code, name, "exec"), S.__dict__)
        try:
            S._selectable_hint_in_a_form_comes_to_rest(); print("   selectable hint,", name, "- OK", flush=True)
        except AssertionError as exc:
            print("   selectable hint,", name, "- FAIL", exc, flush=True)
    sys.exit()

for size in ((1024, 768), (1920, 1080)):
    print("=== screen", K.screen(*size), flush=True)
    if sys.argv[1] == "src":
        env = {**os.environ, "PYTHONPATH": f"src{os.pathsep}{Path(__file__).parent}"}; subprocess.run([sys.executable, __file__, "checks"], env=env)
        if size[0] == 1920:
            t = time.time(); q = subprocess.run([sys.executable, "-c", "import sys; from listen_to_me.selftest import gui_smoke; sys.exit(gui_smoke())"], env={**env, "PYTHONUTF8": "1"}, capture_output=True, text=True, encoding="utf-8", errors="replace"); lines = (q.stdout + q.stderr).splitlines()
            print("gui_smoke on the real desktop: exit code", q.returncode, f"{time.time() - t:.0f} s,", sum(x.startswith("OK ") for x in lines), "OK,", [x for x in lines if x.startswith("FAIL") or "Error" in x][:8])
    elif size[0] == 1920:
        log = Path(os.environ["TEMP"]) / "listen-to-me-selftest.log"; log.unlink(missing_ok=True); t = time.time(); q = subprocess.run([sys.argv[1], "--selftest"]); lines = log.read_text(encoding="utf-8", errors="replace").splitlines()
        print("exe --selftest: exit code", q.returncode, f"{time.time() - t:.0f} s,", sum(x.startswith("OK ") for x in lines), "OK,", [x for x in lines if x.startswith(("FAIL", "RESULT")) or "Error" in x or "Windows names" in x or "PortAudio supports" in x or "Windows reports" in x])

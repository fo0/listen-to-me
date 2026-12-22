"""TEMPORARY (#534): a foreign text window; mirrors its content to a file.
Creating <file>.clear empties it."""
import os, sys, tkinter as tk
path = sys.argv[1]
r = tk.Tk(); r.title(sys.argv[2] if len(sys.argv) > 2 else "FIELD"); r.geometry("440x200+5+5")
t = tk.Text(r, font=("Segoe UI", 12)); t.pack(fill="both", expand=True); t.focus_force()
last = [None]
def dump():
    if os.path.exists(path + ".clear"):
        t.delete("1.0", "end")
        try: os.unlink(path + ".clear")
        except OSError: pass
    s = t.get("1.0", "end-1c")
    if s != last[0]:
        last[0] = s; open(path, "w", encoding="utf-8", newline="").write(s)
    r.after(40, dump)
dump(); r.mainloop()

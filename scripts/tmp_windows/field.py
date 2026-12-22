"""TEMPORARY (#534): a foreign text window; mirrors its content to a file."""
import sys, tkinter as tk
r = tk.Tk(); r.title(sys.argv[2] if len(sys.argv) > 2 else "FIELD"); r.geometry("520x220+10+10")
t = tk.Text(r, font=("Segoe UI", 12)); t.pack(fill="both", expand=True); t.focus_force()
last = [None]
def dump():
    s = t.get("1.0", "end-1c")
    if s != last[0]:
        last[0] = s; open(sys.argv[1], "w", encoding="utf-8", newline="").write(s)
    r.after(60, dump)
dump(); r.mainloop()

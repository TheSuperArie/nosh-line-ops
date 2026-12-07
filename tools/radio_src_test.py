"""בדיקה: מריץ מקורות של radio_agent בלי להעלות. env NAMES (פסיקים)"""
import os, subprocess, sys
os.environ.setdefault("YM_TOKEN", "x")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "server"))
import radio_agent as r
for n in os.environ.get("NAMES", "seg,103b").split(","):
    try:
        items = r.SRC[n]()
    except Exception as e:
        print("SRC", n, "ERR", e); continue
    print("SRC", n, len(items))
    for i in items[:5]:
        print("  ", i[0][:20], "|", i[1][:60], "|", i[2][:110])
    if items and items[0][2].startswith("p103:"):
        u = r.p103_mp3(items[0][2][5:])
        h = subprocess.run(["curl", "-sSIL", "-m", "30", "-A", r.UA, u], capture_output=True, text=True).stdout
        print("MP3", u, [l for l in h.splitlines() if l.lower().startswith(("http/", "content-length", "content-type"))])

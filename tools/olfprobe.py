"""אבחון חד פעמי (קריאה בלבד): אילו פרקים יש בדף אולפן שישי ומה יש בדף של כל אחד."""
import re, sys, os
sys.path.insert(0, "server")
import editions_agent as e
e.log = lambda *a: print("LOG", *a, flush=True)
e.MAKO_GAP = 20
from curl_cffi import requests as cr
e.cffi = lambda: cr
st = {}
u = e.find_show12("אולפן שישי", st)
print("SHOW", u)
pg = e.mako_get(u)
seen = {}
for h, t in e.mako_links(pg):
    c = h.split("#")[0].split("?")[0]
    if re.search(r"/VOD-\w+\.htm$", c):
        if len(t) > len(seen.get(c, "")) or c not in seen: seen[c] = t
print("N", len(seen))
for c, t in list(seen.items())[:40]: print("EP", c, "|", t[:120])
print("PICK", e.latest12("אולפן שישי", st))
cand = [c for c, t in seen.items() if "25.12.26" in t or "26.12.26" in t][:5] or list(seen)[:3]
for c in cand:
    try: p = e.mako_get(c)
    except Exception as x: print("ERR", c, x); continue
    q = p.replace("\\/", "/")
    print("PAGE", c, len(p), re.findall(r"<title>(.*?)</title>", p)[:1])
    print("  csmil", re.findall(r'/i/[^"\'\s<>]+?m3u8', q)[:3], "m3u8", re.findall(r'[^"\s]{0,140}m3u8[^"\s]{0,40}', q)[:4])
    for k in ("videoChannelId","vcmId","guid","galleryChannelId","duration","isLive","subscriber","drm","isDrm","premium","isFull","media","videoData","playlist"):
        m = re.findall(r'"%s"\s*:\s*("[^"]{0,120}"|[\w.]+|\{.{0,160})' % k, q)
        if m: print("  ", k, m[:4])

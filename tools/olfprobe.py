import os, re, sys, time, collections, subprocess
sys.path[:0] = ["server", "tools"]
import line_report as lr
for p in ("ivr2:/Log/LogFolderEnterExit-2026-12.ymgr", "ivr2:/Log/LogPlaybackPlayStop/LogPlaybackPlayStop.2026-12.ymgr"):
    old = len(lr.call("GetTextFile", what=p).get("contents") or ""); rs = lr.rows(lr.text(p))
    c = collections.Counter(r.get("EnterDate") for r in rs)
    print("LOGTEST", p[-34:], "old chars", old, "rows", len(rs), {d: c[d] for d in ("23/12/2026","24/12/2026","25/12/2026","26/12/2026","27/12/2026")}, "fields", sorted(rs[-1])[:14] if rs else "")
    print("   listeners", {d: len({r.get("Phone") for r in rs if r.get("EnterDate")==d}) for d in ("24/12/2026","25/12/2026","26/12/2026")})
import editions_agent as e
from curl_cffi import requests as cr
e.cffi = lambda: cr; e.MAKO_GAP = 15; e.ffmpeg = lambda: "ffmpeg"; e.log = lambda *a: print("LOG", *[re.sub(r"hmac=\w+","hmac=X",str(x)) for x in a], flush=True)
B="https://www.mako.co.il/mako-vod-channel2-news/ulpan-shishi-2026/053bc76808c02a10/"
for v, sec in (("VOD-16140415bc6a2a1033.htm", None), ("VOD-f4edee1ea9282a1033.htm", 60)):
    try:
        t=time.time(); e.grab12(B+v, "/tmp/x.mp3", sec)
        d=subprocess.run(["ffprobe","-v","error","-show_entries","format=duration,size","-of","csv=p=0","/tmp/x.mp3"],capture_output=True,text=True).stdout
        vol=subprocess.run(["ffmpeg","-i","/tmp/x.mp3","-t","600","-af","volumedetect","-f","null","-"],capture_output=True,text=True).stderr
        print("GRAB", v, "OK", d.strip(), re.findall(r"mean_volume: \S+", vol), f"{time.time()-t:.0f}s")
    except Exception as x: print("GRAB", v, "FAIL", re.sub(r"hmac=\w+","hmac=X",str(x))[:400])

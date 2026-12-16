"""סיכום דקות חודשי לקו (ספירות בלבד - המאגר ציבורי, לא מדפיסים מספרים). env MONTH=YYYY-MM"""
import collections, json, os, re, urllib.parse, urllib.request
from datetime import datetime
from zoneinfo import ZoneInfo
API = "https://www.call2all.co.il/ym/api/"
KEY = os.environ["YM_TOKEN"].strip()
def call(name, **p):
    p["token"] = KEY
    r = urllib.request.urlopen(urllib.request.Request(API + name, data=urllib.parse.urlencode(p).encode()), timeout=180)
    return json.loads(r.read().decode("utf-8", "replace"))
def rows(t):
    return [dict(x.split("#", 1) for x in ln.split("%") if "#" in x) for ln in t.splitlines() if "#" in ln]
def hms(s):
    m = re.fullmatch(r"(\d{1,2}):(\d{2})(?::(\d{2}))?", s or "")
    return int(m[1]) * 3600 + int(m[2]) * 60 + int(m[3] or 0) if m else None
now = datetime.now(ZoneInfo("Asia/Jerusalem"))
M = os.environ.get("MONTH") or now.strftime("%Y-%m")
lst = call("GetIVR2Dir", path="ivr2:/Log")
print("Log files:", sorted(f.get("name") for f in (lst.get("files") or []) + (lst.get("ini") or []) + (lst.get("dirs") or [])))
fr = rows(call("GetTextFile", what=f"ivr2:/Log/LogFolderEnterExit-{M}.ymgr").get("contents") or "")
print("folder rows:", len(fr), "fields:", sorted(fr[0].keys()) if fr else None)
calls = collections.defaultdict(list); byday = collections.Counter(); phones = set()
for r in fr:
    calls[r.get("CallId")].append(r); phones.add(r.get("Phone"))
sum_folder = sum(int(r.get("TimeTotal") or 0) for r in fr)
# משך שיחה = מהכניסה הראשונה ליציאה האחרונה (לפי שעות), נופל ל-סכום TimeTotal
call_sec = 0
for cid, rs in calls.items():
    st = [hms(r.get("EnterTime")) for r in rs if hms(r.get("EnterTime")) is not None]
    en = [hms(r.get("ExitTime")) for r in rs if hms(r.get("ExitTime")) is not None]
    s = (max(en) - min(st)) if st and en and max(en) >= min(st) else sum(int(r.get("TimeTotal") or 0) for r in rs)
    call_sec += s
    byday[(rs[0].get("EnterDate") or "?")] += s
print(f"MONTH {M}: calls={len(calls)} listeners={len(phones)}")
print(f"sum of folder TimeTotal = {sum_folder/60:.0f} min")
print(f"call duration (first enter -> last exit) = {call_sec/60:.0f} min")
for d in sorted(byday, key=lambda x: x[3:5] + x[:2]):
    print(" ", d, f"{byday[d]/60:.0f} min")
for nm in ("GetSession",):
    try:
        d = call(nm); print(nm, {k: v for k, v in d.items() if k not in ("token",) and not re.search(r"phone|mail|name", k, re.I)})
    except Exception as e:
        print(nm, "err", e)
for f in (f"IncomingCount_{M}.ini", "LogCounters.ini"):
    t = call("GetTextFile", what=f"ivr2:/Log/{f}").get("contents") or ""
    t = re.sub(r"0\d{8,9}|972\d{8,9}", lambda m: "…" + m[0][-3:], t)  # בלי מספרי טלפון בלוג ציבורי
    print("==", f, len(t), "chars"); print(t[:1500])

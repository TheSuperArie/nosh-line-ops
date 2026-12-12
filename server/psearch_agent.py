"""חיפוש אישי בקו (שלוחה 7, עם סיסמה) - 13/12/2026.
המאזין מקליט בשלוחה 7/1 (פודקאסט) או 7/2 (יוטיוב) מה הוא רוצה לשמוע. הסוכן הזה בודק כל 15 שניות אם יש הקלטה חדשה,
מעביר אותה ל-AgentCode (כדי שלא תטופל פעמיים) ומפעיל ב-GitHub (nosh-line-ops, אירוע psearch) את התמלול, החיפוש
והקראת 5 אפשרויות (7/3) שהמאזין בוחר ביניהן במקש 1-5. בשבת לא רץ (מנהל הסוכנים עוצר אותו)."""
import base64, json, re, os, time, urllib.parse, urllib.request
from datetime import datetime
try:
    from zoneinfo import ZoneInfo
except ImportError:  # פייתון 3.8
    from backports.zoneinfo import ZoneInfo

API = "https://www.call2all.co.il/ym/api/"
KEY = os.environ.get("YM_TOKEN", "").strip().strip("'\"").strip()
REPO = "TheSuperArie/nosh-line-ops"
IL = ZoneInfo("Asia/Jerusalem")
SOURCES = [("pod", "/7/1"), ("yt", "/7/2")]  # שלוחת הקלטה -> סוג החיפוש
EVERY = 15


def log(*a):
    print(datetime.now(IL).strftime("%d/%m %H:%M:%S"), "[psearch]", *a, flush=True)


def ym(name, **p):
    p["token"] = KEY
    req = urllib.request.Request(API + name, data=urllib.parse.urlencode(p).encode())
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


def gh_token():
    q = urllib.parse.urlencode({"token": KEY, "path": "ivr2:/AgentCode/gh.txt"})
    with urllib.request.urlopen(API + "DownloadFile?" + q, timeout=60) as r:
        d = r.read()
    if d.startswith(b"B64:"):
        d = base64.b64decode(d[4:])
    return d.decode().strip()


def dispatch(payload):
    body = json.dumps({"event_type": "psearch", "client_payload": payload}).encode()
    req = urllib.request.Request(f"https://api.github.com/repos/{REPO}/dispatches", data=body, method="POST", headers={
        "Authorization": "Bearer " + gh_token(), "Accept": "application/vnd.github+json", "Content-Type": "application/json",
        "User-Agent": "nosh-line"})
    with urllib.request.urlopen(req, timeout=40) as r:
        return r.status


pending = []  # הקלטות שכבר הועברו ל-AgentCode אבל ההפעלה ב-GitHub נכשלה - מנסים שוב
log("started")
while True:
    try:
        for mode, folder in SOURCES:
            d = ym("GetIVR2Dir", path="ivr2:" + folder)
            for f in d.get("files") or []:
                nm = f.get("name") or ""
                if not re.match(r"^\d{3}\.wav$", nm):
                    continue
                dst = "ivr2:/AgentCode/psq_%s_%s.wav" % (datetime.now(IL).strftime("%y%m%d%H%M%S") + nm[:3], mode)
                r = ym("FileAction", action="move", what=f"ivr2:{folder}/{nm}", target=dst)
                if r.get("responseStatus") != "OK":
                    log("move failed", folder, nm, str(r)[:150])
                    continue
                log("new request", mode, folder, nm, "->", dst)
                # מנקים את החיפוש הקודם מיד: השער (7/8), תפריט האפשרויות (7/3/M1000) והתוצאות (7/3/1-5) - המאזין מחכה
                # בלולאה 7/5 -> 7/4 -> 7/8 עד שהאפשרויות החדשות מוכנות
                for what in ["/7/8/000.wav", "/7/3/M1000.wav"] + ["/7/3/%d/000.wav" % i for i in range(1, 6)]:
                    try:
                        ym("FileAction", action="delete", what="ivr2:" + what)
                    except Exception:  # noqa: BLE001
                        pass
                pending.append({"mode": mode, "src": dst})
        while pending:
            p = pending[0]
            code = dispatch(p)
            log("dispatched", p["mode"], p["src"], code)
            pending.pop(0)
    except Exception as e:  # noqa: BLE001
        log("error", str(e)[:200])
    time.sleep(EVERY)

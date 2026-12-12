"""חיפוש אישי בקו (שלוחה 7, עם סיסמה) - 13/12/2026. לכל מתקשר תוצאות משלו.
המאזין מקליט בשלוחה 7/1 (פודקאסט) או 7/2 (יוטיוב). הסוכן בודק כל 15 שניות אם יש הקלטה חדשה, מוצא ביומן ההקלטות
(record_log.ymgr) מי הקליט, מעביר את ההקלטה ל-AgentCode ומפעיל ב-GitHub (nosh-line-ops, אירוע psearch) את התמלול,
החיפוש והקראת 5 האפשרויות - לתיקייה האישית של המתקשר /7/99/<מספר>:
  8 = "שער" (קיים רק כשהאפשרויות מוכנות), 3 = תפריט האפשרויות (M1000), 3/1-5 = התוצאות.
ההמתנה משותפת: 7/5 (הודעה) -> 7/4 (צלילים) -> 7/8 (מעבר לפי המספר המזוהה, FileGoToFolder.ini) -> /7/99/<מספר>/8.
גם 7/3 ("החיפוש האחרון") מעביר לפי המספר. כל מספר ברשימה הלבנה של הקו מקבל תיקייה מראש; מספר חדש - כשהוא מחפש.
בשבת לא רץ (מנהל הסוכנים עוצר אותו). מספרי טלפון לא נכתבים ללוג."""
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
SLOTS = "ivr2:/AgentCode/psearch_slots.json"   # {"phone": slot}
ROOT = "/7/99"  # שתי ספרות - אי אפשר להגיע אליה בהקשה מהתפריט (תוצאות של אחרים)
EVERY = 15
PLAY = ("control_play1=seconds_minus\ncontrol_play3=seconds_plus\ncontrol_play7=minut_minus\ncontrol_play9=minut_plus\n"
        "control_play5=wait\ncontrol_play4=next\ncontrol_play0=root\ncontrol_play2=noop\ncontrol_play8=noop\ncontrol_play6=plus\nplay_beep=no")


def log(*a):
    print(datetime.now(IL).strftime("%d/%m %H:%M:%S"), "[psearch]", *a, flush=True)


def ym(name, **p):
    p["token"] = KEY
    req = urllib.request.Request(API + name, data=urllib.parse.urlencode(p).encode())
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


def text(path):
    try:
        return ym("GetTextFile", what=path).get("contents") or ""
    except Exception:  # noqa: BLE001
        return ""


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


def norm_phone(p):
    p = re.sub(r"\D", "", p or "")
    return "0" + p[3:] if p.startswith("972") else p


def load_slots():
    try:
        return {k: int(v) for k, v in json.loads(text(SLOTS) or "{}").items()}
    except ValueError:
        return {}


def provision(slot):
    """תיקייה אישית: /7/9/<slot>/8 שער, /3 תפריט, /3/1-5 תוצאות."""
    b = f"{ROOT}/{slot}"
    exts = [(b, "menu", f"type=menu\ntitle=חיפוש אישי {slot}"),
            (b + "/8", "playfile", f"type=playfile\ntitle=שער {slot}\nstart=min\nplayfile_end_goto={b}/3\nplayfile_error_goto=/7/4\nplay_beep=no"),
            (b + "/3", "menu", f"type=menu\ntitle=אפשרויות {slot}")]
    exts += [(f"{b}/3/{i}", "playfile", f"type=playfile\ntitle=תוצאה {i}\nstart=min\nplayfile_end_goto={b}/3\nplayfile_error_goto={b}/3\n{PLAY}")
             for i in range(1, 6)]
    for path, typ, ini in exts:
        ym("UpdateExtension", path=path, type=typ)
        ym("UploadTextFile", what=f"ivr2:{path}/ext.ini", contents=ini)


def save_slots(slots):
    ym("UploadTextFile", what=SLOTS, contents=json.dumps(slots))
    # המעברים לפי המספר המזוהה: 7/8 -> השער האישי, 7/3 -> תפריט האפשרויות האישי
    ym("UploadTextFile", what="ivr2:/7/8/FileGoToFolder.ini",
       contents="\n".join(f"{p}={ROOT}/{s}/8" for p, s in sorted(slots.items())))
    ym("UploadTextFile", what="ivr2:/7/3/FileGoToFolder.ini",
       contents="\n".join(f"{p}={ROOT}/{s}/3" for p, s in sorted(slots.items())))


def slot_for(phone, slots):
    """מחזיר את מספר התיקייה של המתקשר; מספר חדש מקבל תיקייה חדשה."""
    if phone in slots:
        return slots[phone]
    s = max(list(slots.values()) + [0]) + 1
    provision(s)
    slots[phone] = s
    save_slots(slots)
    log("new slot", s)
    return s


def sync_whitelist(slots):
    """כל מספר ברשימה הלבנה של הקו מקבל תיקייה מראש (כדי שהחיפוש הראשון שלו יגיע אליו)."""
    nums = [norm_phone(l) for l in text("ivr2:/WhiteList.ini").splitlines()]
    new = [n for n in nums if len(n) >= 9 and n not in slots]
    for n in new[:5]:  # כמה בכל פעם, שלא ייתקע
        slot_for(n, slots)
    return len(new)


def caller_of(folder, filenum):
    """מי הקליט את הקובץ: השורה האחרונה ביומן ההקלטות עם אותו מספר קובץ."""
    who = ""
    for line in text(f"ivr2:{folder}/record_log.ymgr").splitlines():
        f = dict(x.split("#", 1) for x in line.strip().split("%") if "#" in x)
        if f.get("FileNumber") == filenum:
            who = norm_phone(f.get("Phone"))
    return who


pending = []  # הקלטות שכבר הועברו ל-AgentCode אבל ההפעלה ב-GitHub נכשלה - מנסים שוב
slots = load_slots()
if not slots:  # פעם ראשונה: תיקייה 0 = מתקשר לא מזוהה
    provision(0)
    save_slots(slots)
log("started, slots", len(slots))
last_sync = 0
while True:
    try:
        for mode, folder in SOURCES:
            d = ym("GetIVR2Dir", path="ivr2:" + folder)
            for f in d.get("files") or []:
                nm = f.get("name") or ""
                if not re.match(r"^\d{3}\.wav$", nm):
                    continue
                phone = caller_of(folder, nm[:3])
                s = slot_for(phone, slots) if phone else 0
                dst = "ivr2:/AgentCode/psq_%s_%s.wav" % (datetime.now(IL).strftime("%y%m%d%H%M%S") + nm[:3], mode)
                r = ym("FileAction", action="move", what=f"ivr2:{folder}/{nm}", target=dst)
                if r.get("responseStatus") != "OK":
                    log("move failed", folder, nm, str(r)[:150])
                    continue
                base = f"{ROOT}/{s}"
                log("new request", mode, "slot", s)
                # מנקים את החיפוש הקודם של המתקשר מיד - הוא מחכה בלולאה עד שהשער (8) שלו נפתח מחדש
                for what in [base + "/8/000.wav", base + "/3/M1000.wav"] + [f"{base}/3/{i}/000.wav" for i in range(1, 6)]:
                    try:
                        ym("FileAction", action="delete", what="ivr2:" + what)
                    except Exception:  # noqa: BLE001
                        pass
                pending.append({"mode": mode, "src": dst, "base": base})
        while pending:
            p = pending[0]
            code = dispatch(p)
            log("dispatched", p["mode"], p["base"], code)
            pending.pop(0)
        if time.time() - last_sync > 3600:
            n = sync_whitelist(slots)
            last_sync = time.time() - (3300 if n > 5 else 0)  # נשארו עוד - ממשיכים בעוד 5 דק'
    except Exception as e:  # noqa: BLE001
        log("error", str(e)[:200])
    time.sleep(EVERY)

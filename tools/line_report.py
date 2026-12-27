"""דוח האזנה יומי לקו נווה שלום -> מייל לאריה, עם תווית נפרדת בג'ימייל.
המאגר ציבורי: לא מדפיסים מספרי טלפון או שמות ללוג - רק ספירות. התוכן יוצא רק במייל.
מקורות (ימות): Log/LogFolderEnterExit-YYYY-MM.ymgr (זמן בכל שלוחה), Log/LogPlaybackPlayStop*.ymgr (זמן בכל קובץ, מ-10/12/2026).
שמות: ivr2:/AgentCode/line_names.json (או whitelist.json במאגר הפרטי דרך GH_DISPATCH), אחרת 4 ספרות אחרונות.
env: DAYS=yyyy-mm-dd,... (ברירת מחדל: אתמול; ביום ראשון גם שישי), TO (ברירת מחדל: המשתמש עצמו)."""
import base64, collections, html, imaplib, json, os, re, smtplib, time, urllib.parse, urllib.request
from datetime import datetime, timedelta
from email.mime.text import MIMEText
from email.utils import make_msgid
from zoneinfo import ZoneInfo

IL = ZoneInfo("Asia/Jerusalem")
API = "https://www.call2all.co.il/ym/api/"
KEY = os.environ["YM_TOKEN"].strip()
CFG = dict(l.split("=", 1) for l in os.environ.get("COLUMNS_CFG", "").replace("\r", "").split("\n") if "=" in l)
USER = CFG.get("user", "").strip()
PASS = (os.environ.get("GMAIL_APP_PASSWORD") or CFG.get("pass", "")).replace(" ", "").strip()
LABEL = os.environ.get("REPORT_LABEL", "דוח הקו נווה שלום")


class YemotError(Exception):
    pass


def call(name, **p):
    p["token"] = KEY
    req = urllib.request.Request(API + name, data=urllib.parse.urlencode(p).encode())
    with urllib.request.urlopen(req, timeout=120) as r:
        d = json.loads(r.read().decode("utf-8", "replace"))
    msg = str(d.get("message") or "")
    if d.get("responseStatus") == "EXCEPTION" and re.search(r"token|login|locked|password", msg, re.I):
        raise YemotError(msg)  # בעיית התחברות - לא לשלוח דוח של אפסים
    return d


def text(path):
    """(27/12) קובץ טקסט מעל 1 מגה חוזר ריק מ-GetTextFile (היומן החודשי עבר את זה) - ואז מורידים אותו כקובץ."""
    t = call("GetTextFile", what=path).get("contents") or ""
    for i in range(3):
        if t:
            break
        try:
            with urllib.request.urlopen(API + "DownloadFile?" + urllib.parse.urlencode({"token": KEY, "path": path}), timeout=120) as r:
                got = r.read().decode("utf-8", "replace")
            if "#" in got[:2000] and "%" in got[:2000]:  # שורות יומן, לא הודעת שגיאה
                t = got
            else:
                break
        except Exception:  # noqa: BLE001 - בלי פירוט ללוג הציבורי
            time.sleep(5)
    return t


def rows(t):
    out = []
    for ln in t.splitlines():
        if "#" in ln:
            out.append(dict(x.split("#", 1) for x in ln.split("%") if "#" in x))
    return out


def names():
    try:  # קודם: ivr2:/AgentCode/line_names.json ({מספר: שם}) - נשמר מוצפן-בהעברה (linecmd dec)
        m = json.loads(text("ivr2:/AgentCode/line_names.json") or "{}")
        if m:
            return m
    except Exception as e:
        print("names file:", type(e).__name__)
    tok = os.environ.get("GH_DISPATCH", "").strip()
    if not tok:
        return {}
    try:
        req = urllib.request.Request("https://api.github.com/repos/TheSuperArie/nosh-phone-line/contents/config/whitelist.json",
                                     headers={"Authorization": "Bearer " + tok, "Accept": "application/vnd.github.raw"})
        d = json.loads(urllib.request.urlopen(req, timeout=30).read().decode())
        m = {v: k for k, v in (d.get("members") or {}).items()}
        m.update({v: k for k, v in (d.get("extra_names") or {}).items()})
        for n in d.get("manager") or []:
            m.setdefault(n, "מנהל הקו")
        return m
    except Exception as e:
        print("names: not available", type(e).__name__)
        return {}


def mutf7(s):  # שם תיבה ב-IMAP (UTF-7 מותאם)
    out, buf = [], ""
    def flush():
        nonlocal buf
        if buf:
            b = base64.b64encode(buf.encode("utf-16-be")).decode().rstrip("=").replace("/", ",")
            out.append("&" + b + "-")
            buf = ""
    for ch in s:
        if 0x20 <= ord(ch) <= 0x7e:
            flush()
            out.append("&-" if ch == "&" else ch)
        else:
            buf += ch
    flush()
    return "".join(out)


def fmt_min(sec):
    m = round(sec / 60)
    return f"{m // 60}:{m % 60:02d} שע'" if m >= 60 else f"{m} דק'"


def main():
    now = datetime.now(IL)
    if os.environ.get("DAYS"):
        days = [datetime.strptime(x.strip(), "%Y-%m-%d").date() for x in os.environ["DAYS"].split(",") if x.strip()]
    else:
        y = now.date() - timedelta(days=1)
        days = [y] if now.weekday() != 6 else [now.date() - timedelta(days=2), y]  # ראשון: שישי + מוצ"ש
    want = {d.strftime("%d/%m/%Y") for d in days}
    months = sorted({d.strftime("%Y-%m") for d in days} | {now.strftime("%Y-%m")})

    folder_rows = []
    for m in months:
        folder_rows += rows(text(f"ivr2:/Log/LogFolderEnterExit-{m}.ymgr"))
    lst = call("GetIVR2Dir", path="ivr2:/Log")
    play_files = [f.get("name") for f in (lst.get("files") or []) + (lst.get("ini") or []) if (f.get("name") or "").startswith("LogPlaybackPlayStop")]
    play_rows = []
    for nm in play_files:
        play_rows += rows(text("ivr2:/Log/" + nm))
    if not play_rows:  # (24/12) הקובץ החודשי גדל מדי וחוזר ריק מ-20/12 - קוראים את הקבצים היומיים של הימים שבדוח
        for d in days:
            path = f"ivr2:/Log/LogPlaybackPlayStop/LogPlaybackPlayStop.{d:%Y-%m-%d}.ymgr"
            for _ in range(3):
                got = rows(text(path))
                if got:
                    play_rows += got
                    break
                time.sleep(10)
    if not play_rows:  # (13/12) ימות שומרים בתת-תיקייה: Log/LogPlaybackPlayStop/LogPlaybackPlayStop.YYYY-MM.ymgr (+ קבצים יומיים - לא קוראים, כפול)
        for m in months:
            play_rows += rows(text(f"ivr2:/Log/LogPlaybackPlayStop/LogPlaybackPlayStop.{m}.ymgr"))
    NM = names()
    who = lambda p: NM.get(p) or ("מספר …" + p[-4:] if p else "?")

    title = {}
    since = (os.environ.get("SINCE") or "").strip()  # (13/12) "07:00" - רק האזנות מהשעה הזאת והלאה
    def after(r):
        if not since:
            return True
        m = re.match(r"(\d{1,2}):(\d{2})", r.get("EnterTime") or r.get("Time") or r.get("StartTime") or "")
        return bool(m) and f"{int(m[1]):02d}:{m[2]}" >= since
    day_rows = [r for r in folder_rows if r.get("EnterDate") in want and after(r)]
    month_key = now.strftime("/%m/%Y") if now.day > 1 else days[-1].strftime("/%m/%Y")
    mon_rows = [r for r in folder_rows if (r.get("EnterDate") or "").endswith(month_key)]
    per, tot, calls, mon = collections.defaultdict(collections.Counter), collections.Counter(), collections.defaultdict(set), collections.Counter()
    ext, extu = collections.Counter(), collections.defaultdict(set)
    for r in folder_rows:
        title[r.get("Folder", "")] = r.get("PathTitle", "")
    for r in day_rows:
        p, s, fo = r.get("Phone", ""), int(r.get("TimeTotal") or 0), r.get("Folder", "")
        per[p][fo] += s; tot[p] += s; calls[p].add(r.get("CallId")); ext[fo] += s; extu[fo].add(p)
    for r in mon_rows:
        mon[r.get("Phone", "")] += int(r.get("TimeTotal") or 0)

    T = lambda fo: html.escape(f"{title.get(fo) or fo} ({fo})")
    css = "border-collapse:collapse;font-family:Arial;font-size:14px"
    td = 'style="border:1px solid #ccc;padding:4px 8px"'
    def table(head, body):
        h = "".join(f"<th {td}>{x}</th>" for x in head)
        b = "".join("<tr>" + "".join(f"<td {td}>{x}</td>" for x in r) + "</tr>" for r in body)
        return f'<table dir="rtl" style="{css}"><tr style="background:#eee">{h}</tr>{b}</table>'

    daystr = " + ".join(d.strftime("%d/%m") for d in days) + (f" מהשעה {since}" if since else "")
    parts = [f'<div dir="rtl" style="font-family:Arial"><h2>דוח האזנה - {daystr}</h2>',
             f"<p>{len(tot)} מאזינים, סך הכול {fmt_min(sum(tot.values()))}.</p>"]
    if tot:
        parts.append("<h3>לפי מאזין</h3>" + table(["מאזין", "זמן", "שיחות", "איפה בעיקר"], [
            [html.escape(who(p)), fmt_min(s), len(calls[p]),
             ", ".join(f"{html.escape(title.get(fo) or fo)} {fmt_min(v)}" for fo, v in per[p].most_common(3) if v >= 30)]
            for p, s in tot.most_common()]))
        parts.append("<h3>לפי שלוחה</h3>" + table(["שלוחה", "זמן", "מאזינים"], [
            [T(fo), fmt_min(s), len(extu[fo])] for fo, s in ext.most_common() if s >= 30]))

    # זמן בכל קובץ
    pr = [r for r in play_rows if (r.get("EnterDate") in want or r.get("Date") in want) and after(r)]
    if pr:
        fkey = lambda r: (r.get("Folder", ""), r.get("Current") or r.get("File") or r.get("What") or "?")
        ft, fu, flen = collections.Counter(), collections.defaultdict(set), {}
        fpp = collections.defaultdict(collections.Counter)
        for r in pr:
            k, s = fkey(r), int(r.get("TimeTotal") or 0)
            ft[k] += s; fu[k].add(r.get("Phone", "")); fpp[k][r.get("Phone", "")] += s
            fl = r.get("FileLength") or ""
            if fl.isdigit():
                flen[k] = int(fl)
            elif re.fullmatch(r"\d+(:\d{1,2}){1,2}", fl):  # "1:18:36" / "12:05"
                flen[k] = sum(int(x) * 60 ** i for i, x in enumerate(reversed(fl.split(":"))))
        body = []
        for k, s in ft.most_common():
            if s < 30:
                continue
            ln = flen.get(k)
            lens = (fmt_min(ln if ln < 100000 else ln / 1000)) if ln else ""
            body.append([T(k[0]), html.escape(k[1]), lens, fmt_min(s), len(fu[k]),
                         ", ".join(f"{html.escape(who(p))} {fmt_min(v)}" for p, v in fpp[k].most_common(6) if v >= 30)])
        parts.append("<h3>לפי קובץ (פרק)</h3>" + table(["שלוחה", "קובץ", "אורך", "זמן האזנה", "מאזינים", "מי שמע"], body))
    else:
        parts.append("<p style='color:#777'>רישום לפי קובץ: אין עדיין נתונים לימים האלה (הרישום התחיל ב-10/12/2026).</p>")

    if mon:
        parts.append("<h3>מתחילת החודש</h3>" + table(["מאזין", "זמן"], [[html.escape(who(p)), fmt_min(s)] for p, s in mon.most_common(15)]))
    parts.append("<p style='color:#777;font-size:12px'>נשלח אוטומטית מ-nosh-line-ops (line_report). לא נשלח בשבת וביום טוב.</p></div>")

    msg = MIMEText("".join(parts), "html", "utf-8")
    msg["Subject"] = f"דוח האזנה לקו - {daystr}"
    msg["From"] = f"דוח הקו <{USER}>"
    msg["To"] = os.environ.get("TO") or USER
    mid = make_msgid(domain="nosh-line")
    msg["Message-ID"] = mid
    with smtplib.SMTP_SSL("smtp.gmail.com", 465) as s:
        s.login(USER, PASS)
        s.send_message(msg)
    print("sent", "listeners", len(tot), "rows", len(day_rows), "play_rows", len(pr), "names", len(NM))

    # תווית: יוצרים (אם אין) ומדביקים להודעה שהגיעה לתיבה
    box = '"' + mutf7(LABEL) + '"'
    M = imaplib.IMAP4_SSL("imap.gmail.com")
    M.login(USER, PASS)
    M.create(box)
    allbox = "INBOX"
    for ln in M.list()[1] or []:
        if b"\\All" in ln:
            allbox = '"' + ln.decode().rsplit(' "', 1)[-1].strip('"') + '"'
    for _ in range(12):
        M.select(allbox)
        typ, data = M.search(None, "HEADER", "Message-ID", mid)
        ids = (data[0] or b"").split()
        if ids:
            for i in ids:
                print("label", M.store(i, "+X-GM-LABELS", box)[0])
            break
        time.sleep(5)
    else:
        print("label: message not found")
    M.logout()


def warn(err):
    """אין גישה לימות - מייל אזהרה במקום דוח ריק."""
    body = ("<div dir='rtl' style='font-family:Arial'><h2>⚠️ דוח ההאזנה לא נוצר - אין גישה לימות</h2>"
            f"<p>ימות ענו: <b>{html.escape(err)}</b></p>"
            "<p>כנראה הסיסמה של הקו שונתה או שהחשבון ננעל. כל עוד זה כך גם הסוכנים בשרת לא מעלים כלום לקו.</p>"
            "<p style='color:#777;font-size:12px'>נשלח אוטומטית מ-nosh-line-ops (line_report).</p></div>")
    msg = MIMEText(body, "html", "utf-8")
    msg["Subject"] = "⚠️ דוח האזנה לקו - אין גישה לימות"
    msg["From"] = f"דוח הקו <{USER}>"
    msg["To"] = os.environ.get("TO") or USER
    with smtplib.SMTP_SSL("smtp.gmail.com", 465) as s:
        s.login(USER, PASS)
        s.send_message(msg)
    print("warning sent (yemot login error)")


if __name__ == "__main__":
    try:
        main()
    except YemotError as e:
        warn(str(e))
        raise SystemExit(1)

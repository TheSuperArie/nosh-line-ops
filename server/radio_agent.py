"""סוכן הרדיו לקו נווה שלום - רץ בשרת (בלי GitHub): בודק כל 5 דקות אם עלתה תוכנית מלאה חדשה,
מוריד את ה-MP3 ישירות מהאתר ומעלה לשלוחה (ימות ממיר בעצמו). שמות קבצים קבועים: החדש מקבל את המספר הגבוה.
פתחי וזמרי (גלי ישראל) א'-ה' -> 2/1/1 | ינון מגל ובן כספית (103) ב'-ד' -> 2/1/2 | מחשבות בע"מ (גלצ) ו' -> 2/2
שניים עד ארבע (103, רון שלום ויואב כהן) א'-ה' -> 2/2 | אראל סג"ל (103, פיד Omny) א'-ה' -> 2/2
קלמן ליברמן (כאן רשת ב, פיד Omny) א'-ד' -> 2/2 (עולה בערך 10:10)
רצועת המאזינים של 103 (12:00-14:00, מגיש אחר כל יום) א'-ה' -> 2/2, רק למגישים שברשימה (CALL_WANT)
אבי רצון בבוקר + שרון גל (גלי ישראל) -> 2/2"""
import html, io, json, os, platform, re, stat, subprocess, tarfile, time, urllib.parse, urllib.request
from datetime import datetime
try:
    from zoneinfo import ZoneInfo
except ImportError:  # פייתון 3.8
    from backports.zoneinfo import ZoneInfo

API = "https://www.call2all.co.il/ym/api/"
KEY = os.environ.get("YM_TOKEN", "").strip().strip("'\"").strip()
DIR = os.path.dirname(os.path.abspath(__file__))
STATE = os.path.join(DIR, "radio_state.json")
TMP = os.path.join(DIR, "radio_tmp.mp3")
IL = ZoneInfo("Asia/Jerusalem")
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124 Safari/537.36"
GLZ = ("https://www.omnycontent.com/d/playlist/6dcbc33f-1fb6-49de-9ae2-ad8a00c01523/"
       "71453d31-14da-43ed-ae4a-adef00df863c/755c5b83-44d1-4a8c-b88f-adef00e16066/podcast.rss")
SEG = ("https://www.omnycontent.com/d/playlist/178d72a7-a889-4132-8008-a5cc014ed109/"
       "70b9dbd1-1145-4daa-ad6d-b1ab00ab51df/d7f009d3-e14c-46d1-a4f8-b1ab00abb1c6/podcast.rss")  # אראל סג"ל (103)
KAN_KL = ("https://www.omnycontent.com/d/playlist/23f697a0-7e6a-4e96-a223-a82c00962b12/"
          "38b086c1-4375-4278-b26b-a98a00c5b2ec/59a27663-2872-491f-92b2-a98a00c5b2ec/podcast.rss")  # קלמן ליברמן (כאן ב)
# יום: 0=שני ... 4=שישי 6=ראשון (weekday של פייתון)
SHOWS = [  # (שם, ימים, שעות, תיקייה, כמה לשמור)
    ("gly", (6, 0, 1, 2, 3), (9, 20), "/2/1/1", 6),
    ("103", (0, 1, 2), (9, 20), "/2/1/2", 6),
    ("glz", (4,), (7, 15), "/2/2", 30),
    ("103b", (6, 0, 1, 2, 3), (16, 23), "/2/2", 30),  # שניים עד ארבע - רק מ-16:00 (הפריט מופיע בפיד לפני שהקובץ מוכן)
    ("seg", (6, 0, 1, 2, 3), (7, 23), "/2/2", 30),  # אראל סג"ל (ביקש 25/11)
    ("kan", (6, 0, 1, 2, 3), (10, 20), "/2/2", 30),
    ("efr", (5, 6, 0, 1, 2, 3), (0, 24), "/2/1/4", 7),  # הרב אפרים בן צבי (103, מוצ"ש 21-23) - ביקש ישראל מנדלסון 10/12; 23/12: שבע אחרונות
    ("call", (6, 0, 1, 2, 3), (14, 24), "/2/2", 30),  # (31/12) תוכנית המאזינים ב-103, לפי מגיש
    ("avi", (6, 0, 1, 2, 3), (8, 20), "/2/2", 30),  # (31/12) אבי רצון בבוקר (גלי ישראל, 07:00)
    ("sharon", (6, 0, 1, 2, 3), (9, 20), "/2/2", 30),  # (31/12) שרון גל (גלי ישראל, 08:00)
    ("babli", (6, 0, 1, 2, 3, 5), (12, 24), "/2/2", 30),  # מעייריב עם איצלה כץ (בבלי) - ביקש 01/12; עולה בערב ~20:00-22:30  # קלמן ליברמן א'-ד' (ביקש 26/11); ה' רק בשביל ההעלאה הראשונה
]


# (28/12) אורך מינימלי בדקות לתוכנית מלאה: ב-28.12 "שניים עד ארבע" עלתה 8.5 דק' מתוך 100 - קצר מזה = מורידים שוב
MIN_MIN = {"gly": 60, "103": 60, "103b": 60, "seg": 30, "kan": 60, "efr": 80,
           "call": 60, "avi": 25, "sharon": 25}
SHORT_GIVEUP = 6  # אחרי 6 ניסיונות קצרים (חצי שעה ויותר) - כנראה באמת תוכנית קצרה, מעלים כמו שהיא


class TooShort(RuntimeError):
    pass


STATUS = []


def log(*a):
    line = datetime.now(IL).strftime("%d/%m %H:%M") + " " + " ".join(str(x) for x in a)
    print("[radio]", line, flush=True)
    STATUS.append(line)
    del STATUS[:-60]
    try:
        ym("UploadTextFile", what="ivr2:/AgentCode/radio_status.txt", contents="\n".join(STATUS))
    except Exception:  # noqa: BLE001
        pass


def get(url):
    r = subprocess.run(["curl", "-sSL", "-m", "60", "-A", UA, url], capture_output=True)
    if r.returncode:
        raise RuntimeError(r.stderr.decode("utf-8", "replace")[:200])
    return r.stdout.decode("utf-8", "replace")


def ym(name, **p):
    p["token"] = KEY
    req = urllib.request.Request(API + name, data=urllib.parse.urlencode(p).encode())
    with urllib.request.urlopen(req, timeout=120) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


# ---------- מקורות: מחזירים [(מזהה, כותרת, קישור mp3)] מהחדש לישן ----------
def rss(url, need_full):
    out = []
    for it in re.findall(r"<item>(.*?)</item>", get(url), re.S)[:15]:
        if need_full == "omny":  # בפיד Omny התוכנית המלאה מסומנת episodeType full
            if "<itunes:episodeType>full" not in it and "המלאה" not in it:
                continue
        m = re.search(r"<title>(.*?)</title>", it, re.S)
        t = re.sub(r"^<!\[CDATA\[|\]\]>$", "", html.unescape(m.group(1)).strip()) if m else ""
        d = re.search(r"<description>(.*?)</description>", it, re.S)
        d = re.sub(r"\s+", " ", re.sub(r"^<!\[CDATA\[|\]\]>$", "", html.unescape(d.group(1)).strip())) if d else ""
        if need_full is True and "המלאה" not in t and d.startswith("התוכנית המלאה"):
            t = d[:80]  # באתר 103 לפעמים הכותרת שגויה ("1") והתיאור הוא "התוכנית המלאה <תאריך>"
        enc = re.search(r'<enclosure[^>]*url="([^"]+)"', it)
        if t and enc and (need_full is not True or "המלאה" in t):
            out.append((t, t, html.unescape(enc.group(1))))
    return out


SEG_PAGE = "https://103fm.maariv.co.il/program/%D7%90%D7%A8%D7%90%D7%9C-%D7%A1%D7%92%D7%9C.aspx"


EFR_PAGE = "https://103fm.maariv.co.il/program/%D7%94%D7%A8%D7%91-%D7%90%D7%A4%D7%A8%D7%99%D7%9D-%D7%91%D7%9F-%D7%A6%D7%91%D7%99.aspx"


def site103(page, pat="התוכנית המלאה"):
    """פרקי 'התוכנית המלאה' מדף התוכנית באתר 103 (מהחדש לישן): (מזהה, כותרת, 'p103:'+מזהה+'|'+קוד תוכנית)."""
    pg = get(page)
    out, ids = [], set()
    for m in re.finditer(r">([^<>]*(?:" + pat + r")[^<>]*)<", pg):
        lk = re.findall(r"ZrqvnVq=([A-Z]+)&(?:amp;)?c41t4nzV[qQ]=([A-Z]+)", pg[max(0, m.start() - 4000):m.start()])
        if lk and lk[-1][0] not in ids:
            ids.add(lk[-1][0])
            out.append((lk[-1][0], html.unescape(m.group(1)).strip(), f"p103:{lk[-1][0]}|{lk[-1][1]}"))
    return out


def p103_mp3(code):
    """קישור mp3 של פרק 103 לפי דף ההטמעה (data-file="seg61226")."""
    zid, prog = code.split("|")
    a = get(f"https://103embed.maariv.co.il/?ZrqvnVq={zid}&c41t4nzVQ={prog}")
    f = re.search(r'data-file="([a-z]+\d+)"', a)
    if not f:
        raise RuntimeError("no data-file in 103 embed page")
    return "https://103files.streamgates.net/103files/" + f.group(1) + ".mp3"


FULL_MIN = 80 * 1048576  # תוכנית של שעתיים ב-128k היא כ-110MB


def efr():
    """הרב אפרים בן צבי. (23/12) ב-19/12 האתר פרסם את התוכנית בלי המילים 'התוכנית המלאה' והסוכן דילג עליה -
    לכן מקבלים גם כותרת עם תאריך בלבד, בתנאי שהקובץ בגודל של תוכנית שלמה."""
    out = []
    for it in site103(EFR_PAGE, r"התוכנית המלאה|\d{1,2} ב[א-ת]+ 20\d\d"):
        if "המלאה" not in it[1]:
            try:
                h = subprocess.run(["curl", "-sSIL", "-m", "60", "-A", UA, p103_mp3(it[2][5:])],
                                   capture_output=True, text=True).stdout
                if int((re.findall(r"(?i)content-length: (\d+)", h) or ["0"])[-1]) < FULL_MIN:
                    continue
            except Exception:  # noqa: BLE001
                continue  # נבדוק שוב בסבב הבא
        out.append(it)
    return out


# (31/12) רצועת המאזינים של 103, 12:00-14:00: לכל מגיש קבוע דף משלו, ומחליף מופיע בדף של המגיש הקבוע עם השם שלו.
CALL_PAGES = ("ED", "LEJ", "KIE", "FJH")  # סג"ל עצבני, אברי גלעד, ברק סרי, גיא פלג
CALL_WANT = r"קופמן|אברי גלעד|אראל|סג\W{0,2}ל עצבני|לוינסון|יוסף חדא?ד"
CALL_BLOCK = r"פלג|ברק סרי"
CALL_DAYS = 2  # רק מהיומיים האחרונים (שלא יעלו תוכניות ישנות)
MONTHS = ("ינואר", "פברואר", "מרץ", "אפריל", "מאי", "יוני", "יולי", "אוגוסט", "ספטמבר", "אוקטובר", "נובמבר", "דצמבר")


def ep_date(t):
    """תאריך מתוך כותרת כמו 'התוכנית המלאה 31.12.26' או '30 בדצמבר 2026'."""
    m = re.search(r"(\d{1,2})[./](\d{1,2})[./](\d{2,4})", t)
    if m:
        d, mo, y = (int(x) for x in m.groups())
    else:
        m = re.search(r"(\d{1,2}) ב?(" + "|".join(MONTHS) + r") (20\d\d)", t)
        if not m:
            return None
        d, mo, y = int(m.group(1)), MONTHS.index(m.group(2)) + 1, int(m.group(3))
    try:
        return datetime(y + 2000 if y < 100 else y, mo, d).date()
    except ValueError:
        return None


def call_ok(speaker, text):
    """האם להעלות: שם שכתוב בתיאור הפרק קובע, ואם אין - שם המגיש שמעל הפרק. שם חסום פוסל תמיד."""
    who = text if re.search(CALL_WANT + "|" + CALL_BLOCK, text) else speaker
    return bool(re.search(CALL_WANT, who)) and not re.search(CALL_BLOCK, who)


CALL_SKIPPED = set()


def call():
    today, out = datetime.now(IL).date(), []
    clean = lambda x: re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", x))).strip()
    for code in CALL_PAGES:
        pg = get("https://103fm.maariv.co.il/programs/complete_episodes.aspx?c41t4nzVQ=" + code)
        blocks = re.split(r'(?=<a href="[^"]*ZrqvnVq=[A-Z]+[^"]*" id="[^"]*fullShowLink_)', pg)[1:]
        if not blocks:
            raise RuntimeError("no episodes in 103 page " + code)
        for b in blocks:
            sp = re.search(r'Program_Title_Full_\d+"[^>]*>(.*?)</div>', b, re.S)
            if not sp:
                continue
            speaker, text = clean(sp.group(1)), clean(b[sp.end():sp.end() + 700].split("</a>")[0])
            iid, day = re.search(r"ZrqvnVq=([A-Z]+)", b).group(1), ep_date(text)
            if not day or not 0 <= (today - day).days <= CALL_DAYS:
                continue
            if call_ok(speaker, text):
                out.append((day, (iid, f"תוכנית המאזינים, {speaker} {day:%d.%m}", f"p103:{iid}|{code}")))
            elif iid not in CALL_SKIPPED:
                CALL_SKIPPED.add(iid)
                log("call: skipping", speaker, f"{day:%d.%m}")
    return [i for _, i in sorted(out, key=lambda x: x[0], reverse=True)]


def gly(word="פתחי"):
    progs = []
    for ep in ("GetProgramShowOnTopMenu", "GetPodcastShowOnTopMenu"):
        progs += json.loads(get(f"https://api_new.radiodarom.co.il/api/Program/{ep}?radioStationId=2") or "[]")
    out = []
    for p in [p for p in progs if word in (p.get("title") or "")][:2]:
        page = get(f"https://www.gly.co.il/program?id={p['id']}")
        data = json.loads(re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', page, re.S).group(1))
        for day in (data["props"]["pageProps"]["programData"].get("itemsByDate") or [])[:3]:
            for it in day.get("items") or []:
                if it.get("isFullProgram") and it.get("item_stream_url"):
                    out.append((str(it.get("itemId")), it.get("itemTitle") or "", it["item_stream_url"]))
    return out


def babli():
    """מהדורות מעייריב מדף הקטגוריה של בבלי (מהחדש לישן). כל כתבה = מהדורה עם וידאו HLS משלה."""
    pg = get("https://www.babli.co.il/mayriv")
    links = list(dict.fromkeys(re.findall(r'href="/mayriv/([a-z0-9-]+)"', pg)))[:10]
    return [(lk, lk, "babli:" + lk) for lk in links]


class NoVideo(RuntimeError):
    """כתבה בלי וידאו (למשל טור דעה) - לא מהדורה."""


NOVIDEO_GIVEUP = 3  # כתבה בלי וידאו: אחרי 3 בדיקות (15 דק') מדלגים עליה ולא נתקעים עליה כל הערב


def babli_stream(slug):
    """(כותרת, קישור HLS בשמע הנמוך ביותר) מתוך דף הכתבה."""
    a = get("https://www.babli.co.il/mayriv/" + slug)
    t = html.unescape((re.search(r"<title>(.*?)</title>", a, re.S) or [0, slug])[1]).split("|")[0].strip()
    m = re.search(r"https://stream\.babli\.co\.il/[0-9a-f-]+/", a)
    if not m:
        raise NoVideo("no video in page")
    return t, m.group(0) + "240p/video.m3u8"


SRC = {
    "babli": babli,
    "gly": gly,
    "avi": lambda: gly("אבי רצון"),
    "sharon": lambda: gly("שרון גל"),
    "call": call,
    "103": lambda: rss("https://103fm.maariv.co.il/rss/mediarss.aspx?programId=262", True),
    "glz": lambda: rss(GLZ, False),
    "103b": lambda: rss("https://103fm.maariv.co.il/rss/mediarss.aspx?programId=627", True),
    "seg": lambda: site103(SEG_PAGE),
    "efr": efr,  # עד 07/12 מפיד Omny (SEG) - דילג על ימים, למשל 6/12
    "kan": lambda: rss(KAN_KL, False),
}
FIRST_UPLOAD = {"seg", "kan", "babli", "efr", "call", "avi", "sharon"}  # בהפעלה הראשונה מעלים מיד את החדשה ביותר (ולא רק מהבאה)
ONCE_A_DAY = {"kan"}  # הפיד כבד (5MB) - אחרי שעלה הפרק של היום לא בודקים שוב עד מחר
SEED_ONLY_DAYS = {"kan": (3,), "efr": (1, 2, 3)}  # ביום ה' רק עד שההעלאה הראשונה הצליחה (אין שידור ביום ה')


def load():
    try:
        return json.load(open(STATE, encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {"seen": {}}


def save(st):
    json.dump(st, open(STATE + ".tmp", "w", encoding="utf-8"), ensure_ascii=False)
    os.replace(STATE + ".tmp", STATE)


def list_nums(folder, tries=20):
    """המספרים של קבצי ההודעות בשלוחה. (24/12) כשימות מחזירה שגיאה במקום רשימה - מנסים שוב, ולא מתייחסים לזה כשלוחה ריקה
    (באג: קבצים חדשים קיבלו 100 במקום המספר הבא, ונשמעו אחרונים)."""
    err = ""
    for i in range(tries):
        try:
            d = ym("GetIVR2Dir", path="ivr2:" + folder)
            if d.get("responseStatus") == "OK" and "files" in d:
                return sorted(int(m.group(1)) for f in d.get("files") or [] for m in [re.match(r"^(\d{3})\.wav$", f.get("name", ""))] if m)
            err = str(d.get("message") or d)[:120]
        except Exception as e:  # noqa: BLE001
            err = str(e)[:120]
        if i < tries - 1:
            time.sleep(30)
    raise RuntimeError(f"ימות לא החזירה את רשימת הקבצים של {folder}: {err}")


def next_slot(folder, keep):
    nums = list_nums(folder)
    for n in nums[:max(0, len(nums) - (keep - 1))]:
        ym("FileAction", action="delete", what=f"ivr2:{folder}/{n:03d}.wav")
    return f"{(nums[-1] + 1) if nums else 100:03d}"


def ffmpeg():
    """ffmpeg סטטי בתיקייה bin (ימות דוחה קבצים גדולים - 413 - לכן מקטינים לפני ההעלאה)."""
    ff = os.path.join(DIR, "bin", "ffmpeg")
    if not os.path.exists(ff):
        os.makedirs(os.path.dirname(ff), exist_ok=True)
        arm = "aarch64" in platform.machine() or "arm" in platform.machine()
        t = subprocess.run(["curl", "-sSL", "-m", "600", "https://johnvansickle.com/ffmpeg/releases/ffmpeg-release-"
                            + ("arm64" if arm else "amd64") + "-static.tar.xz"], capture_output=True).stdout
        with tarfile.open(fileobj=io.BytesIO(t), mode="r:xz") as tf:
            m = next(x for x in tf.getmembers() if x.name.endswith("/ffmpeg"))
            open(ff, "wb").write(tf.extractfile(m).read())
        os.chmod(ff, os.stat(ff).st_mode | stat.S_IEXEC)
    return ff


def upload(url, folder, keep, title, min_min=0):
    small = TMP + ".small.mp3"
    if url.startswith("babli:"):  # וידאו HLS - ffmpeg מוריד ומחלץ שמע ישירות
        title, src = babli_stream(url[6:])
        c = subprocess.run([ffmpeg(), "-y", "-loglevel", "error", "-user_agent", UA, "-headers",
                            "Referer: https://www.babli.co.il/\r\n", "-i", src, "-vn", "-ac", "1", "-ar", "16000",
                            "-b:a", "24k", small], capture_output=True, timeout=1800)
        if not c.returncode and os.path.exists(small) and os.path.getsize(small) < 300000:
            c = subprocess.CompletedProcess(c.args, 1, b"", b"too short")
    else:
        if url.startswith("p103:"):
            url = p103_mp3(url[5:])
        r = subprocess.run(["curl", "-sSL", "-m", "1800", "-A", UA, "-o", TMP, url], capture_output=True)
        if r.returncode or not os.path.exists(TMP) or os.path.getsize(TMP) < 500000:
            raise RuntimeError("download failed: " + r.stderr.decode("utf-8", "replace")[:150])
        c = subprocess.run([ffmpeg(), "-y", "-loglevel", "error", "-i", TMP, "-vn", "-ac", "1", "-ar", "16000",
                            "-b:a", "24k", small], capture_output=True)
        os.remove(TMP)
    if c.returncode or not os.path.exists(small):
        raise RuntimeError("ffmpeg failed: " + c.stderr.decode("utf-8", "replace")[:150])
    os.replace(small, TMP)
    mb = os.path.getsize(TMP) / 1048576
    mins = os.path.getsize(TMP) / 180000  # 24k לשנייה = 180,000 בתים לדקה
    if mins < min_min:
        os.remove(TMP)
        raise TooShort(f"only {mins:.1f} min (expected {min_min}+) - cut file, will retry")
    slot = next_slot(folder, keep)
    out = subprocess.run(["curl", "-sS", "-m", "3600", "-F", f"token={KEY}", "-F", f"path=ivr2:{folder}/{slot}.wav",
                          "-F", "convertAudio=1", "-F", f"file=@{TMP};filename={slot}.mp3", API + "UploadFile"],
                         capture_output=True, text=True).stdout
    os.remove(TMP)
    if '"OK"' not in out:
        raise RuntimeError("upload failed: " + out[:200])
    log(f"uploaded {title[:60]} -> {folder}/{slot} ({mb:.0f}MB)")


def cycle(st):
    now = datetime.now(IL)
    for name, days, (h1, h2), folder, keep in SHOWS:
        if now.weekday() not in days or not (h1 <= now.hour < h2):
            continue
        today = now.strftime("%Y-%m-%d")
        if name in ONCE_A_DAY and st.setdefault("done", {}).get(name) == today:
            continue
        if now.weekday() in SEED_ONLY_DAYS.get(name, ()) and st["done"].get(name):
            continue
        try:
            items = SRC[name]()
        except Exception as e:  # noqa: BLE001
            log("check failed", name, str(e)[:150])
            continue
        seen = st["seen"].get(name)
        st["seen"][name] = list(dict.fromkeys((seen or []) + [i[0] for i in items]))[-80:]
        if seen is None and name in FIRST_UPLOAD and items:
            seen = [i[0] for i in items[1:]]
            st["seen"][name] = list(dict.fromkeys(seen + [items[0][0]]))
            log("first look", name, len(items), "- uploading the newest now")
        if seen is None:
            log("first look", name, len(items), "(not uploading old ones)")
            save(st)
            continue
        fails = st.setdefault("fails", {}).setdefault(name, {})
        for k in [k for k in fails if k not in {i[0] for i in items}]:
            del fails[k]
        for iid, title, url in [i for i in items if i[0] not in seen][:1]:  # רק החדש ביותר
            if not fails.get(iid):
                log("new", name, title[:50], "- downloading")
            try:
                upload(url, folder, keep, title, MIN_MIN.get(name, 0) if st.get("short", {}).get(iid, 0) < SHORT_GIVEUP else 0)
                st.get("short", {}).pop(iid, None)
                fails.pop(iid, None)
                if name in ONCE_A_DAY:
                    st.setdefault("done", {})[name] = today
            except NoVideo:
                n = fails[iid] = fails.get(iid, 0) + 1
                if n >= NOVIDEO_GIVEUP:
                    log("SKIP", name, title[:50], f"- no video after {n} checks (not an edition)")
                    fails.pop(iid, None)
                else:
                    if n == 1:
                        log("no video yet", name, title[:50], "- will check again")
                    st["seen"][name].remove(iid)
            except Exception as e:  # noqa: BLE001
                if isinstance(e, TooShort):
                    sh = st.setdefault("short", {})
                    sh[iid] = sh.get(iid, 0) + 1
                log("FAILED", name, title[:50], str(e)[:200])
                st["seen"][name].remove(iid)  # ננסה שוב בסבב הבא
        save(st)


if __name__ == "__main__":
    log("radio agent started")
    st = load()
    while True:
        try:
            cycle(st)
        except Exception as e:  # noqa: BLE001
            log("cycle error", str(e)[:200])
        time.sleep(300)

"""(16/12) ראיונות -> שלוחה 4/1, מהשרת (לא תלוי בשעות הלא-אמינות של cron בגיטהאב).
כל 20 דקות (07:00-23:40): קורא את ה-RSS של ערוצי החדשות ביוטיוב, לוקח סרטונים חדשים של היום (לא shorts),
שולח את הכותרות (+ תחילת התיאור) ל-Gemini שמחליט מה מהם ראיון/שיחה עם אדם (לא רק לפי המילה "ראיון").
לכל מועמד: בדיקת טריות - חיפוש הכותרת בגוגל חדשות (RSS) ו-Gemini משווה תאריכים: ראיון ישן שהערוץ העלה מחדש = נפסל.
(חיפוש מובנה של Gemini - google_search - לא זמין במפתח החינמי.)
מאגר המועמדים מדורג לפי צפיות לשעה; פעם ב-80 דקות נשלח הכי טוב ל-GitHub (event interviews, payload vids),
שם tools/interviews.py בודק אורך (4-90 דק') ומעלה (כותרת + ערוץ מוקראים לפני). עד DAY_MAX ביום (נספר מ-interviews_state.json).
לוג: ivr2:/AgentCode/interviews_status.txt. בשבת לא רץ (מנהל הסוכנים עוצר)."""
import asyncio, base64, html, json, os, re, subprocess, sys, tempfile, time, urllib.parse, urllib.request, uuid
from datetime import datetime, timedelta
try:
    from zoneinfo import ZoneInfo
except ImportError:  # פייתון 3.8
    from backports.zoneinfo import ZoneInfo

API = "https://www.call2all.co.il/ym/api/"
KEY = os.environ.get("YM_TOKEN", "").strip().strip("'\"").strip()
IL = ZoneInfo("Asia/Jerusalem")
REPO = "TheSuperArie/nosh-line-ops"
DIR = os.path.dirname(os.path.abspath(__file__))
STATE = os.path.join(DIR, "interviews_agent_state.json")
MODELS = ["gemini-3.5-flash-lite", "gemini-3.6-flash", "gemini-3.5-flash"]
EVERY = 20 * 60          # בדיקת RSS
GAP = 30 * 60            # מרווח מינימלי בין שליחות ל-GitHub (16/12: ביקש הרבה יותר ראיונות)
DAY_MAX = 15
KEEP = 80                # כמה קבצים נשמרים ב-4/1 (16/12: עשרות ביום מכל התחנות)
HOURS = (7, 24)
CHANNELS = {  # מזהה ערוץ -> איך הקריין קורא לו (כמו ב-tools/interviews.py)
    "UCKEImtWikw9usC1pl_9m1nQ": "ערוץ 14",
    "UC_HwfTAcjBESKZRJq6BTCpg": "כאן חדשות",
    "UCvQmPpU20hw1Trss_CVwaew": "חדשות 13",
    "UCisowXt5wZkp2sR3rFh9lnQ": "איי עשרים וארבע ניוז",
    "UCW4jrUdKsLeZ42v0oonhMXA": "103 אף אם",
    "UCdURFUatW3GUF_0k1F0tcxA": "ערוץ 7",
    "UCKK1JzwJzAVVJToQ4ezjDtg": "כיכר השבת",
    "UCK_gGpOaavwBZ9I4rmWs_QQ": "רדיו קול ברמה",
    "UCpSSzrovhI4fA2PQNItecUA": "וויי נט",
    "UCeF6zU4ao8B0HSkHe-ceA3w": "מקור ראשון",
}
NOT = re.compile(r"שידור חי|התוכנית המלאה|התכנית המלאה|מהדורת|#shorts|פרומו|טריילר|\blive\b"
                 r"|\|\s*\d{1,2} ב[א-ת]+ \d{4}\s*$"  # פינה/תוכנית של 103 ('... | 15 בדצמבר 2026')
                 r"|דוגמנ|ידוענ|טדי|בלומפילד|כדורגל|כדורסל|ספורט|מכבי |הפועל |בית\"ר|מתכון|אופנה"
                 r"|מבצעים|הכי שווים|הכי משתלמ|תעלומה|ארכיאולוג|רפורמ|קונסרבטיב|כוכב רשת|ויראלי|דביבון|^\s*תיעוד:", re.I)  # (17/12) עם הכתבות
# גיבוי כש-Gemini לא זמין: מילים של ראיון + כותרת בסגנון "פלוני: '...'"
FALLBACK = re.compile(r"ריאיון|ראיון|בריאיון|בראיון|מתראיינ|מראיינ|שובר שתיקה|שוברת שתיקה|באולפן|בשיחה עם|משוחח|בשיחה|interview"
                      r"|כתבה מיוחדת|תחקיר|הכתב|הכתבת|^[^:|]{3,40}:\s*[\"'״“]", re.I)

STATUS = []


JOBMODE = bool(os.environ.get("INTV_JOB"))  # (16/12) ריצה בגיטהאב (intvaudio.yml): רק הדפסה, לא דורסים את קובץ הסטטוס של השרת


def log(*a):
    line = datetime.now(IL).strftime("%d/%m %H:%M") + " " + " ".join(str(x) for x in a)
    print("[interviews]", line, flush=True)
    if JOBMODE:
        return
    STATUS.append(line)
    del STATUS[:-80]
    try:
        ym("UploadTextFile", what="ivr2:/AgentCode/interviews_status.txt", contents="\n".join(STATUS))
    except Exception:  # noqa: BLE001
        pass


def curl(url, data_file=None, headers=(), timeout=60):
    cmd = ["curl", "-sSL", "-m", str(timeout), "-A", "Mozilla/5.0"]
    for h in headers:
        cmd += ["-H", h]
    if data_file:
        cmd += ["--data-binary", "@" + data_file]
    r = subprocess.run(cmd + [url], capture_output=True)
    if r.returncode:
        raise RuntimeError(r.stderr.decode("utf-8", "replace")[:200])
    return r.stdout.decode("utf-8", "replace")


def ym(name, **p):
    p["token"] = KEY
    req = urllib.request.Request(API + name, data=urllib.parse.urlencode(p).encode())
    with urllib.request.urlopen(req, timeout=120) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


def download(path):
    q = urllib.parse.urlencode({"token": KEY, "path": path})
    with urllib.request.urlopen(API + "DownloadFile?" + q, timeout=60) as r:
        d = r.read()
    if d.startswith(b"B64:"):
        d = base64.b64decode(d[4:])
    return d.decode("utf-8", "replace").strip()


def read_json(path, default):
    try:
        t = ym("GetTextFile", what=path).get("contents")
        return json.loads(t) if t else default
    except Exception:  # noqa: BLE001
        return default


def dispatch(payload, event="interviews"):
    body = json.dumps({"event_type": event, "client_payload": payload}).encode()
    req = urllib.request.Request(f"https://api.github.com/repos/{REPO}/dispatches", data=body, method="POST", headers={
        "Authorization": "Bearer " + download("ivr2:/AgentCode/gh.txt"), "Accept": "application/vnd.github+json",
        "Content-Type": "application/json", "User-Agent": "nosh-line"})
    with urllib.request.urlopen(req, timeout=40) as r:
        return r.status


# ---------- Gemini ----------
def gemini(prompt, key, json_out=False, search=False):
    body = {"contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {"temperature": 0.1, "maxOutputTokens": 4096,
                                 **({"responseMimeType": "application/json"} if json_out else {})}}
    if search:
        body["tools"] = [{"google_search": {}}]
    err = None
    for i, model in enumerate(MODELS):
        f = os.path.join(tempfile.gettempdir(), f"intv_{uuid.uuid4().hex}.json")
        json.dump(body, open(f, "w"))
        try:
            r = json.loads(curl(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={key}",
                                data_file=f, headers=["Content-Type: application/json"], timeout=180) or "{}")
            if "error" in r:
                raise RuntimeError(str(r["error"].get("message"))[:150])
            return "".join(p.get("text", "") for p in r["candidates"][0]["content"]["parts"])
        except Exception as e:  # noqa: BLE001
            err = e
            log("gemini", model, "failed:", str(e)[:100])
            time.sleep(2 + 3 * i)
        finally:
            os.remove(f)
    raise err


def classify(items, key):
    """מחזיר set של vid שהם ראיון/שיחה עם אדם."""
    lines = "\n".join(f'{i["vid"]} | {i["ch"]} | {i["title"]} | {i["desc"][:160]}' for i in items)
    prompt = ("לפניך סרטונים שעלו היום בערוצי חדשות ישראליים ביוטיוב (מזהה | ערוץ | כותרת | תחילת תיאור).\n"
              "סמן שני סוגים של סרטונים, בנושאי חדשות, פוליטיקה, ביטחון, חברה, משפט, כלכלה או ציבור חרדי:\n"
              "א. ראיון או שיחה עם אדם מסוים (פוליטיקאי, שר, חבר כנסת, רב, איש ציבור, מומחה, פרשן שמתראיין, עד לאירוע), "
              "גם אם המילה 'ראיון' לא מופיעה - למשל 'פלוני: \"...\"' או 'השר X תוקף/חושף/מגיב' כשזה קטע שבו הוא עצמו מדבר.\n"
              "ב. (17/12) כתבה חדשותית: כתבה, תחקיר, 'בלעדי', 'כתבה מיוחדת', 'בדיקה', דיווח של כתב מהשטח או מהעולם - "
              "למשל על חקירה, פשע חמור, ביטחון, מצב בלבנון/עזה/איראן, הפגנות, פוליטיקה, החלטות ממשלה, משבר במערכת הבריאות. "
              "רק כתבה בעלת חשיבות חדשותית בישראל.\n"
              "לא לסמן: מהדורה שלמה, שידור חי, תקציר, פינה/תוכנית שלמה של רדיו (כותרת עם שם תוכנית ותאריך), "
              "תיעוד גולמי קצר בלי כתב (למשל 'תיעוד:' של מצלמת אבטחה, 'הגעת הפצוע'), "
              "פרומו, קליפ, סיפורי חיים ו'מסע אישי', לייפסטייל, אוכל, אופנה ודוגמנות, ידוענים, תרבות ובידור, מוזיקה, ספורט, "
              "צרכנות ומבצעים, טיפים, סקרנות וחדשות משונות מהעולם (בעלי חיים, 'כוכב רשת', ויראלי), ארכיאולוגיה והיסטוריה, "
              "רפואה וטיפולים, דתות אחרות וזרמים לא אורתודוקסיים ביהדות, "
              "דרשה או שיעור תורה.\n"
              'החזר JSON בלבד, ראיונות וכתבות יחד: {"picks": ["<מזהה>", ...]}\n\n' + lines)
    t = gemini(prompt, key, json_out=True)
    m = re.search(r"\{.*\}", t, re.S)
    d = json.loads(m.group(0) if m else t)
    return set(d.get("picks") or d.get("interviews") or [])


def news_hits(title):
    """כתבות בגוגל חדשות על אותו נושא: [(תאריך, כותרת)] - כדי לדעת מתי הדברים נאמרו לראשונה."""
    t = re.split(r"\s+[|I]\s+", title)[0]
    t = re.sub(r"[\"'״“”׳:!?.,()\[\]#|]", " ", t)
    words = [w for w in t.split() if len(w) > 1][:9]
    out = []
    for n in (len(words), 6, 4):  # קודם כל הכותרת, ואם אין תוצאות - פחות מילים
        if n < 3 or n > len(words):
            continue
        q = urllib.parse.quote(" ".join(words[:n]))
        try:
            x = curl(f"https://news.google.com/rss/search?q={q}&hl=he&gl=IL&ceid=IL:he", timeout=40)
        except Exception as e:  # noqa: BLE001
            log("news search failed", str(e)[:80])
            return out
        for it in re.findall(r"<item>(.*?)</item>", x, re.S)[:25]:
            tt = html.unescape(re.search(r"<title>(.*?)</title>", it, re.S).group(1))
            pd = re.search(r"<pubDate>(.*?)</pubDate>", it)
            try:
                d = datetime.strptime(pd.group(1)[5:16], "%d %b %Y").strftime("%Y-%m-%d")
            except Exception:  # noqa: BLE001
                continue
            out.append((d, tt[:120]))
        if out:
            break
    return sorted(out)


def fresh(c, key):
    """NEW / OLD / UNKNOWN - האם זה ראיון חדש או ראיון ישן שהערוץ העלה מחדש (לפי תאריכי כתבות בגוגל חדשות)."""
    hits = news_hits(c["title"])
    if not hits:
        return "UNKNOWN", "no news results"
    lines = "\n".join(f"{d} | {t}" for d, t in hits)
    prompt = (f"הערוץ '{c['ch']}' העלה ליוטיוב ב-{datetime.fromtimestamp(c['pub'], IL):%Y-%m-%d} סרטון בשם:\n{c['title']}\n"
              f"תיאור: {c['desc'][:300]}\n\nאלה כתבות מגוגל חדשות (תאריך | כותרת) שנמצאו בחיפוש לפי הכותרת:\n{lines}\n\n"
              "האם הסרטון הוא ראיון/אמירה/כתבה חדשה (מהימים האחרונים), או דברים ישנים שהערוץ העלה מחדש - כלומר הכתבות על "
              "אותם דברים בדיוק (אותו אדם, אותה אמירה) פורסמו לפני יותר משבוע ואין כתבות עליהם מהימים האחרונים? "
              "כתבות על נושא אחר או על אדם אחר לא נחשבות. OLD רק אם אותו ראיון/אותה אמירה של אותו אדם דווחה כבר לפני יותר משבוע; דיון או פאנל על נושא שהתחיל לפני כמה ימים (למשל ממשלה שהוקמה בשבוע שעבר) הוא NEW. כשיש ספק - UNKNOWN. "
              "ענה בשורה הראשונה במילה אחת בלבד: NEW או OLD או UNKNOWN, ובשורה השנייה נימוק קצר עם תאריך.")
    t = gemini(prompt, key).strip()
    m = re.search(r"\b(NEW|OLD|UNKNOWN)\b", t)
    word = m.group(1) if m else "UNKNOWN"
    recent = (datetime.fromtimestamp(c["pub"], IL) - timedelta(days=10)).strftime("%Y-%m-%d")
    if word == "OLD" and any(d >= recent for d, _ in hits):  # (16/12) יש כתבות מ-10 הימים האחרונים - לא פוסלים (נושא חם, לא העלאה מחדש)
        word = "UNKNOWN"
    return word, re.sub(r"\s+", " ", t)[:160]


# ---------- RSS ----------
def today_items(today=None):
    out = []
    today = today or datetime.now(IL).date()
    for ch, cname in CHANNELS.items():
        try:
            x = curl("https://www.youtube.com/feeds/videos.xml?channel_id=" + ch, timeout=40)
        except Exception as e:  # noqa: BLE001
            log("rss failed", cname, str(e)[:80])
            continue
        for e in re.findall(r"<entry>(.*?)</entry>", x, re.S):
            if "/shorts/" in e:
                continue
            m = re.search(r"<yt:videoId>(.*?)<", e)
            if not m:
                continue
            title = html.unescape(re.search(r"<title>(.*?)</title>", e, re.S).group(1)).strip()
            pub = datetime.fromisoformat(re.search(r"<published>(.*?)<", e).group(1)).astimezone(IL)
            if pub.date() != today or NOT.search(title):
                continue
            d = re.search(r"<media:description>(.*?)</media:description>", e, re.S)
            views = int((re.search(r'views="(\d+)"', e) or [0, 0])[1])
            out.append({"vid": m.group(1), "title": title, "ch": cname, "pub": pub.timestamp(), "views": views,
                        "desc": re.sub(r"\s+", " ", html.unescape(d.group(1))).strip() if d else ""})
    return out


# ---------- 103FM: קטעים בודדים מהתוכניות (16/12) - 2 ראיונות ביום מכל תוכנית, מועלים ישירות מהשרת ----------
PROG103 = [  # (מפתח, שם להקראה, מקור)
    ("368", "שבע תשע עם גדעון אוקו ועמיחי אתאלי", "rss"),
    ("262", "ינון מגל ובן כספית", "rss"),
    ("21", "הבוקר טוב עם פנינה בת צבי", "rss"),
    ("262", "ינון מגל ובן כספית", "rss"),
    ("erel", "אראל סג\"ל", "https://103fm.maariv.co.il/program/%D7%90%D7%A8%D7%90%D7%9C-%D7%A1%D7%92%D7%9C.aspx"),
    ("12", "חמש בערב עם רון קופמן ואריה אלדד", "rss"),
]
KAN, GLZ = "23f697a0-7e6a-4e96-a223-a82c00962b12", "6dcbc33f-1fb6-49de-9ae2-ad8a00c01523"
# (16/12) גלצ: הקטעים שהתחנה עצמה חותכת (ראיונות 5-10 דק') - רק כאלה שעלו 07:00-14:30 או 17:00-21:30
OMNY_SEG = [(GLZ, "031bb697-72dd-44a4-92f3-ae52009bdf05", "גלי צה\"ל", 6)]
# תוכניות שמתפרסמות רק כשעה שלמה: Gemini מאזין, מוצא את הראיונות ומסמן זמנים, וחותכים את 2 הטובים
OMNY_FULL = [
    (KAN, "f7a18816-70f8-47ce-96c2-a98a00c5b150", "הבוקר הזה", "כאן רשת ב"),
    (KAN, "38b086c1-4375-4278-b26b-a98a00c5b2ec", "קלמן ליברמן", "כאן רשת ב"),
    (KAN, "9b5e6ab0-c971-40b5-b657-a98a00c5b1c0", "בחצי היום עם אסתי פרז", "כאן רשת ב"),
    (KAN, "2de73518-e478-47f2-9665-ab6d00d233b2", "בנימיני וגואטה", "כאן רשת ב"),
    (GLZ, "6ff2079f-94fa-4034-b51f-ade9006dc936", "חמש בערב", "גלי צה\"ל"),
]
WINDOWS = ((7, 0, 14, 30), (17, 0, 21, 30))
PER_PROG = 2
VOICE = "he-IL-AvriNeural"
MONTHS = {m: i for i, m in enumerate(["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"], 1)}


def clean(t):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", re.sub(r"^<!\[CDATA\[|\]\]>$", "", (t or "").strip())))).strip()


def seg103_today(key, name, src, today=None):
    today = today or datetime.now(IL).date()
    out = []
    if src == "rss":
        x = curl(f"https://103fm.maariv.co.il/rss/mediarss.aspx?programId={key}", timeout=60)
        for it in re.findall(r"<item>(.*?)</item>", x, re.S):
            g = lambda tag: (re.search(rf"<{tag}[^>]*>(.*?)</{tag}>", it, re.S) or [None, ""])[1]
            pd = g("pubDate")
            try:
                d = datetime(int(pd[12:16]), MONTHS[pd[8:11]], int(pd[5:7])).date()
            except Exception:  # noqa: BLE001
                continue
            enc = re.search(r'<enclosure[^>]*url="([^"]+)"', it)
            title = clean(g("title"))
            if d != today or not enc or enc.group(1).endswith("/.mp3") or "המלאה" in title:
                continue
            out.append({"id": enc.group(1).rsplit("/", 1)[-1], "title": title, "desc": clean(g("description")),
                        "url": enc.group(1), "prog": name})
    else:  # דף התוכנית (לאראל סג"ל אין RSS)
        pg = curl(src, timeout=60)
        for m in re.finditer(r'ZrqvnVq=([A-Z]+)&(?:amp;)?c41t4nzV[qQ]=([A-Z]+)"[^>]*id="[^"]*segmentLink[^"]*"(.*?)</a>', pg, re.S):
            body = m.group(3)
            t = re.search(r'class="segment_title"[^>]*>(.*?)</div>', body, re.S)
            i = re.search(r'class="segment_info"[^>]*>(.*?)</div>', body, re.S)
            dt = re.search(r'class="segment_date_txt"[^>]*>(\d\d)/(\d\d)/(\d{4})<', body)
            if not t or not dt or datetime(int(dt.group(3)), int(dt.group(2)), int(dt.group(1))).date() != today:
                continue
            title = clean(t.group(1))
            if "המלאה" in title:
                continue
            out.append({"id": m.group(1), "title": title, "desc": clean(i.group(1)) if i else "",
                        "url": f"p103:{m.group(1)}|{m.group(2)}", "prog": name})
    return out


def p103_mp3(code):
    zid, prog = code.split("|")
    a = curl(f"https://103embed.maariv.co.il/?ZrqvnVq={zid}&c41t4nzVQ={prog}", timeout=60)
    f = re.search(r'data-file="([a-z]+[\d-]+)"', a)
    if not f:
        raise RuntimeError("no data-file in 103 embed page")
    return "https://103files.streamgates.net/103files/" + f.group(1) + ".mp3"


def classify103(items, key):
    """אילו קטעים הם ראיון/שיחה עם אורח (לא דיבור של המגישים בלבד)."""
    lines = "\n".join(f'{i["id"]} | {i["prog"]} | {i["title"]} | {i["desc"][:220]}' for i in items)
    prompt = ("לפניך קטעים מתוכניות רדיו של 103FM מהיום (מזהה | תוכנית | כותרת | תיאור).\n"
              "סמן רק קטעים שהם ראיון או שיחה עם אורח מסוים (שר, ח\"כ, רב, איש ציבור, מומחה, עד, בכיר) בנושאי חדשות, "
              "פוליטיקה, ביטחון, חברה או ציבור חרדי, וגם כתבה או דיווח של כתב מהשטח באותם נושאים. לא לסמן: ויכוח/פינה של המגישים בלבד (למשל 'בן vs. ינון'), מונולוג של מגיש, "
              "השמעת סינקים, ספורט, תרבות, בידור.\n"
              'החזר JSON בלבד: {"interviews": ["<מזהה>", ...]} - מהמעניין ביותר לפחות מעניין.\n\n' + lines)
    t = gemini(prompt, key, json_out=True)
    m = re.search(r"\{.*\}", t, re.S)
    return list(json.loads(m.group(0) if m else t).get("interviews") or [])


def ffmpeg_bin():
    ff = os.path.join(DIR, "bin", "ffmpeg")  # הורד כבר ע"י radio_agent
    if not os.path.exists(ff):
        raise RuntimeError("no static ffmpeg in bin/")
    return ff


def tts_mp3(text, path):
    """(16/12) edge-tts בתוך התהליך (כמו news_agent) אבל בחוט נפרד עם timeout - כדי שלא ייתקע את הסוכן."""
    import threading
    try:
        import edge_tts
    except ImportError:
        subprocess.run([sys.executable, "-m", "pip", "install", "-q", "edge-tts"], capture_output=True, timeout=600,
                       stdin=subprocess.DEVNULL)
        import importlib, site
        importlib.invalidate_caches()
        for d in site.getsitepackages() + [site.getusersitepackages()]:
            if d not in sys.path:
                sys.path.append(d)
        import edge_tts
    for i in range(3):
        res = {}

        def run():
            try:
                asyncio.run(asyncio.wait_for(edge_tts.Communicate(text, VOICE).save(path), 60))
                res["ok"] = os.path.exists(path) and os.path.getsize(path) > 1000
            except Exception as e:  # noqa: BLE001
                res["err"] = repr(e)[:80]
        th = threading.Thread(target=run, daemon=True)
        th.start()
        th.join(80)
        if res.get("ok"):
            return True
        log("tts retry", i, res.get("err") or ("timeout" if th.is_alive() else "empty"))
        time.sleep(15 * (i + 1))
    return False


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


def spoken103(it):
    t = it["title"].strip(' "״“”')
    d = re.split(r"[:•]", it["desc"])[0].strip()
    intro = t + ("." if not t.endswith((".", "?", "!")) else "")
    if d and d not in t:
        intro += " " + d[:160] + "."
    intro += " מתוך " + it["prog"] + " ב-103 אף אם."
    return re.sub(r"[\"״“”]", "", intro.replace('ח"כ', "חבר הכנסת").replace("ח''כ", "חבר הכנסת").replace('יו"ר', "יושב ראש"))


def upload103(it):
    tmp = os.path.join(tempfile.gettempdir(), "intv103_" + uuid.uuid4().hex)
    raw, intro, out = tmp + ".raw", tmp + ".intro.mp3", tmp + ".mp3"
    try:
        url = p103_mp3(it["url"][5:]) if it["url"].startswith("p103:") else it["url"]
        r = subprocess.run(["curl", "-sSL", "-m", "900", "-A", "Mozilla/5.0", "-o", raw, url], capture_output=True)
        if r.returncode or not os.path.exists(raw) or os.path.getsize(raw) < 200000:
            raise RuntimeError("download failed " + r.stderr.decode("utf-8", "replace")[:100])
        fmt = "aformat=sample_rates=16000:channel_layouts=mono"
        if tts_mp3(spoken103(it), intro):
            cmd = [ffmpeg_bin(), "-nostdin", "-y", "-loglevel", "error", "-i", intro, "-i", raw, "-filter_complex",
                   f"[0:a]{fmt},apad=pad_dur=0.6[a0];[1:a]{fmt}[a1];[a0][a1]concat=n=2:v=0:a=1", "-b:a", "24k", out]
        else:
            cmd = [ffmpeg_bin(), "-nostdin", "-y", "-loglevel", "error", "-i", raw, "-ac", "1", "-ar", "16000", "-b:a", "24k", out]
        c = subprocess.run(cmd, capture_output=True, timeout=900, stdin=subprocess.DEVNULL)
        if c.returncode or not os.path.exists(out):
            raise RuntimeError("ffmpeg failed " + c.stderr.decode("utf-8", "replace")[:120])
        slot = next_slot("/4/1", KEEP)
        res = subprocess.run(["curl", "-sS", "-m", "1800", "-F", f"token={KEY}", "-F", f"path=ivr2:/4/1/{slot}.wav",
                              "-F", "convertAudio=1", "-F", f"file=@{out};filename={slot}.mp3", API + "UploadFile"],
                             capture_output=True, text=True).stdout
        if '"OK"' not in res:
            raise RuntimeError("upload failed " + res[:150])
        log(f"103 uploaded -> /4/1/{slot}: {it['prog']} | {it['title'][:60]}")
        return True
    finally:
        for f in (raw, intro, out):
            if os.path.exists(f):
                os.remove(f)


def omny_clips(org, prog, n=12):
    d = json.loads(curl(f"https://api.omny.fm/orgs/{org}/programs/{prog}/clips?pageSize={n}", timeout=60) or "{}")
    out = []
    for c in d.get("Clips", []):
        try:
            pub = datetime.fromisoformat(c["PublishedUtc"][:19] + "+00:00").astimezone(IL)
        except Exception:  # noqa: BLE001
            continue
        out.append({"id": c.get("Id"), "title": (c.get("Title") or "").strip(), "desc": clean(c.get("Description") or ""),
                    "url": c.get("AudioUrl") or "", "pub": pub, "dur": c.get("DurationSeconds") or 0})
    return out


def in_window(dt):
    m = dt.hour * 60 + dt.minute
    return any(a * 60 + b <= m <= c * 60 + d for a, b, c, d in WINDOWS)


def to_sec(v):
    if isinstance(v, (int, float)):
        return float(v)
    parts = [float(p) for p in str(v).strip().split(":")]
    sec = 0.0
    for p_ in parts:
        sec = sec * 60 + p_
    return sec


def audio_dur(path):
    r = subprocess.run([ffmpeg_bin(), "-nostdin", "-i", path], capture_output=True, text=True, stdin=subprocess.DEVNULL)
    m = re.search(r"Duration: (\d+):(\d+):(\d+(?:\.\d+)?)", r.stderr)
    return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3)) if m else 0


def _find_chunk(mp3, show, station, key, dur=0):
    """Gemini מאזין לתוכנית שלמה ומחזיר ראיונות עם זמני התחלה/סיום (שניות), מהמעניין לפחות."""
    data = base64.b64encode(open(mp3, "rb").read()).decode()
    mins = f"{int(dur // 60)}:{int(dur % 60):02d}" if dur else "?"
    prompt = (f"זו הקלטה של התוכנית '{show}' ב{station}, באורך {mins} דקות. מצא את הראיונות עם אורחים (שר, ח\"כ, רב, איש ציבור, "
              "מומחה, בכיר, עד) בנושאי חדשות, פוליטיקה, ביטחון, חברה או ציבור חרדי, וגם כתבות או דיווחים של כתבים באותם נושאים "
              "(אז guest = שם הכתב, למשל 'הכתב פלוני'). לא: מבזקי ומהדורות חדשות, פרסומות, שירים, "
              "דיבור של המגישים בלבד, ספורט, תרבות.\n"
              f"לכל ראיון: start ו-end כמחרוזות 'MM:SS' מתחילת ההקלטה הזו (בין 00:00 ל-{mins}), התחל מעט לפני שהמגיש מציג את האורח "
              "וסיים כשהשיחה איתו (או הכתבה) מסתיימת. ראיון או כתבה שנחתכו בתחילת או בסוף ההקלטה - לא לכלול. "
              "guest = שם ותפקיד האורח, topic = על מה דיבר (משפט קצר), score = עד כמה מעניין 1-10.\n"
              'החזר JSON בלבד: {"interviews": [{"start": "MM:SS", "end": "MM:SS", "guest": "", "topic": "", "score": 0}]} ממוין מהמעניין ביותר.')
    body = {"contents": [{"role": "user", "parts": [{"inline_data": {"mime_type": "audio/mp3", "data": data}}, {"text": prompt}]}],
            "generationConfig": {"temperature": 0.1, "maxOutputTokens": 4096, "responseMimeType": "application/json"}}
    err = None
    for i, model in enumerate(MODELS):
        f = os.path.join(tempfile.gettempdir(), f"intvA_{uuid.uuid4().hex}.json")
        json.dump(body, open(f, "w"))
        try:
            r = json.loads(curl(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={key}",
                                data_file=f, headers=["Content-Type: application/json"], timeout=240) or "{}")
            if "error" in r:
                raise RuntimeError(str(r["error"].get("message"))[:150])
            t = "".join(p.get("text", "") for p in r["candidates"][0]["content"]["parts"])
            m = re.search(r"\{.*\}", t, re.S)
            its = json.loads(m.group(0) if m else t).get("interviews") or []
            out = []
            for x in its:
                try:
                    x["start"], x["end"] = to_sec(x.get("start")), to_sec(x.get("end"))
                except (TypeError, ValueError):
                    continue
                if 0 <= x["start"] < x["end"] and x["end"] - x["start"] >= 150 and (not dur or x["end"] <= dur + 5):
                    out.append(x)
                else:
                    log("dropped bad times", x.get("guest"), x.get("start"), x.get("end"), "dur", dur)
            return out
        except Exception as e:  # noqa: BLE001
            err = e
            log("gemini audio", model, "failed:", str(e)[:100])
            time.sleep(5 + 10 * i)
        finally:
            os.remove(f)
    raise err



def find_interviews(src, show, station, key, chunk=20 * 60, overlap=5 * 60):
    """(16/12) בחלקים של 20 דק' (חפיפה 5) - בקשה אחת ארוכה נדחתה, וזמנים בהקלטה ארוכה יצאו לא אמינים."""
    total = audio_dur(src) or chunk
    found = []
    start = 0
    while start < total - 60:
        part = src + f".p{start}.mp3"
        subprocess.run([ffmpeg_bin(), "-nostdin", "-y", "-loglevel", "error", "-ss", str(start), "-t", str(chunk + overlap), "-i", src,
                        "-ac", "1", "-ar", "16000", "-b:a", "16k", part], capture_output=True, timeout=600, stdin=subprocess.DEVNULL)
        try:
            for x in _find_chunk(part, show, station, key, audio_dur(part)):
                x["start"], x["end"] = x["start"] + start, x["end"] + start
                if not any(abs(x["start"] - y["start"]) < 120 or abs(x["end"] - y["end"]) < 120 for y in found):
                    found.append(x)
        finally:
            if os.path.exists(part):
                os.remove(part)
        start += chunk
    return sorted(found, key=lambda x: -float(x.get("score") or 0))


def upload_audio(src, intro_text, label, ss=None, to=None):
    """src = קובץ מקומי. מוסיף הקדמה מוקראת, חותך (ss/to בשניות) ומעלה ל-4/2."""
    intro, out = src + ".intro.mp3", src + ".out.mp3"
    try:
        fmt = "aformat=sample_rates=16000:channel_layouts=mono"
        cut = ["-ss", str(ss), "-to", str(to)] if ss is not None else []
        if tts_mp3(intro_text, intro):
            cmd = [ffmpeg_bin(), "-nostdin", "-y", "-loglevel", "error", "-i", intro] + cut + ["-i", src, "-filter_complex",
                   f"[0:a]{fmt},apad=pad_dur=0.6[a0];[1:a]{fmt}[a1];[a0][a1]concat=n=2:v=0:a=1", "-b:a", "24k", out]
        else:
            cmd = [ffmpeg_bin(), "-nostdin", "-y", "-loglevel", "error"] + cut + ["-i", src, "-ac", "1", "-ar", "16000", "-b:a", "24k", out]
        c = subprocess.run(cmd, capture_output=True, timeout=900, stdin=subprocess.DEVNULL)
        if c.returncode or not os.path.exists(out):
            raise RuntimeError("ffmpeg failed " + c.stderr.decode("utf-8", "replace")[:120])
        d = audio_dur(out)
        if d < 90:  # (16/12) חיתוך שיצא ריק/קצר (זמנים שגויים) - לא מעלים
            raise RuntimeError(f"cut too short ({d:.0f}s)")
        slot = next_slot("/4/1", KEEP)
        res = subprocess.run(["curl", "-sS", "-m", "1800", "-F", f"token={KEY}", "-F", f"path=ivr2:/4/1/{slot}.wav",
                              "-F", "convertAudio=1", "-F", f"file=@{out};filename={slot}.mp3", API + "UploadFile"],
                             capture_output=True, text=True).stdout
        if '"OK"' not in res:
            raise RuntimeError("upload failed " + res[:150])
        log(f"uploaded -> /4/1/{slot}: {label[:80]} ({d / 60:.1f} min)")
        return True
    finally:
        for f in (intro, out):
            if os.path.exists(f):
                os.remove(f)


def fetch_file(url, path, min_size=200000):
    r = subprocess.run(["curl", "-sSL", "-m", "1200", "-A", "Mozilla/5.0", "-o", path, url], capture_output=True)
    if r.returncode or not os.path.exists(path) or os.path.getsize(path) < min_size:
        raise RuntimeError("download failed " + r.stderr.decode("utf-8", "replace")[:100])


def cycle_omny(st, key):
    today = datetime.now(IL).date()
    st.setdefault("omny", {})
    st.setdefault("seen_omny", [])
    for org, prog, name, cap in OMNY_SEG:  # קטעים מוכנים (גלצ)
        got = st["omny"].setdefault(prog, [])
        if len(got) >= cap:
            continue
        try:
            new = [c for c in omny_clips(org, prog, 20) if c["pub"].date() == today and in_window(c["pub"])
                   and c["id"] not in st["seen_omny"] and 120 <= c["dur"] <= 40 * 60]
        except Exception as e:  # noqa: BLE001
            log("omny fetch failed", name, str(e)[:80])
            continue
        if not new:
            continue
        items = [{"id": c["id"], "title": c["title"], "desc": c["desc"], "prog": name, "url": c["url"]} for c in new]
        try:
            yes = classify103(items, key) if key else [i["id"] for i in items]
        except Exception as e:  # noqa: BLE001
            log("omny classify failed:", str(e)[:80])
            continue
        st["seen_omny"] += [i["id"] for i in items]
        save(st)
        by = {i["id"]: i for i in items}
        for cid in yes:
            if len(got) >= cap or cid not in by:
                continue
            it = by[cid]
            try:  # (16/12) ההורדה וה-ffmpeg בגיטהאב - בשרת של קציר (20% מעבד) ffmpeg נתקע/קרס על קבצי Omny
                dispatch({"job": json.dumps({"kind": "seg", "url": it["url"], "title": it["title"], "desc": it["desc"],
                                             "name": name}, ensure_ascii=False)}, "intvaudio")
                got.append(cid)
                save(st)
                log(f"omny seg sent to GitHub: {name} | {it['title'][:60]}")
            except Exception as e:  # noqa: BLE001
                log("omny seg dispatch failed", str(e)[:100])
    for org, prog, name, station in OMNY_FULL:  # תוכניות שלמות -> בגיטהאב: Gemini מוצא ראיונות וחותך 2
        try:
            eps = [c for c in omny_clips(org, prog, 4) if c["pub"].date() == today and c["dur"] >= 20 * 60
                   and c["id"] not in st["seen_omny"]]
        except Exception as e:  # noqa: BLE001
            log("omny fetch failed", name, str(e)[:80])
            continue
        for ep in eps[:1]:
            try:
                dispatch({"job": json.dumps({"kind": "full", "url": ep["url"], "name": name, "station": station,
                                             "n": PER_PROG}, ensure_ascii=False)}, "intvaudio")
                st["seen_omny"].append(ep["id"])
                save(st)
                log(f"omny full sent to GitHub: {station} {name} ({round(ep['dur'] / 60)} min)")
            except Exception as e:  # noqa: BLE001
                log("omny full dispatch failed", name, str(e)[:100])


def run_job(job, keys):
    """רץ בגיטהאב (intvaudio.yml). job: seg {url,title,desc,name} / full {url,name,station,n}."""
    if not job.get("url") and job.get("prog"):  # בדיקה ידנית: הפרק/הקטע האחרון של תוכנית ב-Omny
        c = omny_clips(job["org"], job["prog"], 3)[int(job.get("i") or 0)]
        job.update(url=c["url"], title=job.get("title") or c["title"], desc=job.get("desc") or c["desc"])
        print("CLIP", c["title"], c["pub"], round(c["dur"] / 60))
    tmp = os.path.join(tempfile.gettempdir(), "job_" + uuid.uuid4().hex + ".src")
    fetch_file(job["url"], tmp, 200000)
    if job["kind"] == "seg":
        t0 = job["title"].strip(' "')
        d = re.split(r"[:•.]", job.get("desc") or "")[0].strip()[:160]
        intro = re.sub(r"[\"״“”]", "", f"{t0}. {d}. מתוך {job['name']}.")
        upload_audio(tmp, intro, f"{job['name']} | {t0}")
        return
    its, err = None, None
    for attempt in range(4):  # Gemini עמוס לפעמים - מנסים בסבלנות, עם שני המפתחות
        for key in keys:
            try:
                its = find_interviews(tmp, job["name"], job["station"], key)
                break
            except Exception as e:  # noqa: BLE001
                err = e
        if its is not None:
            break
        log("gemini busy, waiting", attempt, str(err)[:80])
        time.sleep(60 * (attempt + 1))
    if its is None:
        raise err
    log(f"{job['station']} {job['name']}: {len(its)} interviews", [(x.get('guest'), x.get('start'), x.get('end'), x.get('score')) for x in its])
    for x in its[:int(job.get("n") or 2)]:
        ss, to = max(0, float(x["start"]) - 3), float(x["end"]) + 2
        intro = re.sub(r"[\"״“”]", "", f"{x.get('guest', '')} {('על ' + x['topic']) if x.get('topic') else ''}. מתוך {job['name']} ב{job['station']}.")
        try:
            upload_audio(tmp, intro, f"{job['name']} | {x.get('guest', '')} | {x.get('topic', '')}", ss, to)
        except Exception as e:  # noqa: BLE001
            log("cut/upload failed", x.get("guest"), str(e)[:100])


def cycle103(st, key):
    st.setdefault("r103", {})
    st.setdefault("seen103", [])
    for pkey, name, src in PROG103:
        got = st["r103"].setdefault(pkey, [])
        if len(got) >= PER_PROG:
            continue
        try:
            items = [i for i in seg103_today(pkey, name, src) if i["id"] not in got]
        except Exception as e:  # noqa: BLE001
            log("103 fetch failed", name, str(e)[:80])
            continue
        new = [i for i in items if i["id"] not in st["seen103"]]
        if not new:
            continue
        try:
            yes = classify103(new, key) if key else [i["id"] for i in new]
        except Exception as e:  # noqa: BLE001
            log("103 classify failed:", str(e)[:80])
            continue  # ננסה שוב בסבב הבא (לא מסמנים כנראו)
        st["seen103"] += [i["id"] for i in new]
        save(st)
        by = {i["id"]: i for i in new}
        for vid in yes:
            if len(got) >= PER_PROG or vid not in by:
                continue
            try:
                if upload103(by[vid]):
                    got.append(vid)
                    save(st)
            except Exception as e:  # noqa: BLE001
                log("103 upload failed", by[vid]["title"][:50], str(e)[:100])
        log(f"103 {name}: {len(new)} new segments, picked {len(got)}/{PER_PROG} today")


def load():
    try:
        return json.load(open(STATE))
    except Exception:  # noqa: BLE001
        return {}


def save(st):
    json.dump(st, open(STATE, "w"), ensure_ascii=False)


def cycle(st, key):
    day = datetime.now(IL).strftime("%Y-%m-%d")
    if st.get("day") != day:
        st.clear()
        st.update({"day": day, "seen": [], "pool": {}, "sent": [], "last_sent": 0, "r103": {}, "seen103": [], "omny": {}, "seen_omny": []})
    try:
        cycle103(st, key)
    except Exception as e:  # noqa: BLE001
        log("103 cycle error:", str(e)[:120])
    try:
        cycle_omny(st, key)
    except Exception as e:  # noqa: BLE001
        log("omny cycle error:", str(e)[:120])
    items = today_items()
    for it in items:  # עדכון צפיות למועמדים שכבר במאגר
        if it["vid"] in st["pool"]:
            st["pool"][it["vid"]]["views"] = it["views"]
    new = [it for it in items if it["vid"] not in st["seen"]]
    if new:
        try:
            yes = classify(new, key) if key else None
        except Exception as e:  # noqa: BLE001
            log("classify failed, fallback regex:", str(e)[:80])
            yes = None
        if yes is None:
            yes = {it["vid"] for it in new if FALLBACK.search(it["title"])}
        for it in new:
            st["seen"].append(it["vid"])
            if it["vid"] not in yes:
                continue
            word, why = ("UNKNOWN", "no key")
            if key:
                try:
                    word, why = fresh(it, key)
                except Exception as e:  # noqa: BLE001
                    word, why = "UNKNOWN", "check failed " + str(e)[:60]
            log(f"candidate [{word}] {it['ch']} | {it['title'][:70]} | {it['vid']} | {why[:100]}")
            if word != "OLD":
                st["pool"][it["vid"]] = it
        log(f"checked {len(new)} new videos, pool {len(st['pool'])}")
    save(st)

    done = set(read_json("ivr2:/AgentCode/interesting_done.json", []))
    got = read_json("ivr2:/AgentCode/interviews_state.json", {}).get(day, [])
    pool = [c for v, c in st["pool"].items() if v not in done and v not in st["sent"]]
    if not pool or len(got) >= DAY_MAX or time.time() - st["last_sent"] < GAP:
        return
    now = time.time()
    best = max(pool, key=lambda c: c["views"] / max(1.0, (now - c["pub"]) / 3600))
    try:
        dispatch({"vids": json.dumps([{k: best[k] for k in ("vid", "title", "ch")}], ensure_ascii=False)})
        st["sent"].append(best["vid"])
        st["last_sent"] = now
        save(st)
        log(f"sent to upload ({len(got) + 1}/{DAY_MAX}): {best['ch']} | {best['title'][:70]} | {best['vid']}")
    except Exception as e:  # noqa: BLE001
        log("dispatch failed:", str(e)[:100])


def main():
    st = load()
    key = ""
    log("started")
    while True:
        h = datetime.now(IL).hour
        if HOURS[0] <= h < HOURS[1]:
            if not key:
                try:
                    key = download("ivr2:/AgentCode/gemini.txt")
                    if key.startswith("{"):
                        key = ""
                except Exception:  # noqa: BLE001
                    key = ""
            try:
                cycle(st, key)
            except Exception as e:  # noqa: BLE001
                log("cycle error:", str(e)[:150])
        time.sleep(EVERY)


if __name__ == "__main__":
    main()

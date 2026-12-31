"""מוריד סרטון מיוטיוב (עוגיות + PO token) כשמע ומעלה לשלוחה בשם קבוע (המספר הבא), ושומר רק KEEP אחרונים.
ברירת מחדל: הפטריוטים -> 2/1/3. עם FOLDER/KEEP/DONE/CH/MATCH/LABEL (מ-client_payload של "ytline") - כל סדרה אחרת,
למשל דרשת הרב ברוך רוזנבלום -> 8/2/1 (2 אחרונות)."""
import json, os, re, subprocess, sys, time, urllib.parse, urllib.request
from html import unescape as html_unescape
API = "https://www.call2all.co.il/ym/api/"
KEY = os.environ["YM_TOKEN"].strip()
FOLDER = (os.environ.get("FOLDER") or "/2/1/3").strip()
KEEP = int(os.environ.get("KEEP") or 6)
DONE = (os.environ.get("DONE") or "ivr2:/AgentCode/patriots_done.json").strip()
CH = (os.environ.get("CH") or "UCKEImtWikw9usC1pl_9m1nQ").strip()
MATCH = [w for w in (os.environ.get("MATCH") or "הפטריוטים|המלאה").split("|") if w]
LABEL = (os.environ.get("LABEL") or "PATRIOTS").strip()
INTRO = (os.environ.get("INTRO") or "").strip()  # parasha = לפני הדרשה מקריאים "פרשת ..." (מנוקד)
PLF = (os.environ.get("PLF") or "").strip()  # מעלים רק סרטון שנמצא בפלייליסט של הערוץ ששמו מכיל את המילה הזו


def ym(name, **p):
    p["token"] = KEY
    with urllib.request.urlopen(urllib.request.Request(API + name, data=urllib.parse.urlencode(p).encode()), timeout=120) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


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


CLAIM = DONE.replace("_done.json", "_claim.json") if DONE.endswith("_done.json") else ""


def read_json(path, default):
    try:
        q = urllib.parse.urlencode({"token": KEY, "path": path})
        return json.loads(urllib.request.urlopen(API + "DownloadFile?" + q, timeout=60).read().decode() or "null") or default
    except Exception:  # noqa: BLE001
        return default


def done_list(strict=False):
    """רשימת הסרטונים שכבר עלו. (13/12) אם ימות מחזיר שגיאה (למשל חשבון נעול) מתקבל dict ולא רשימה:
    בבדיקות - רשימה ריקה; בכתיבה (strict) - None, כדי לא לדרוס את הרשימה."""
    try:
        q = urllib.parse.urlencode({"token": KEY, "path": DONE})
        d = json.loads(urllib.request.urlopen(API + "DownloadFile?" + q, timeout=60).read().decode() or "[]")
    except Exception:  # noqa: BLE001
        d = None
    if isinstance(d, list):
        return d
    return None if strict else []


def mark_done(v):
    """מוסיף לרשימת הבוצעו - קורא מחדש לפני כתיבה, ולא כותב אם הקריאה נכשלה."""
    for _ in range(6):
        d = done_list(strict=True)
        if d is not None:
            if v not in d:
                ym("UploadTextFile", what=DONE, contents=json.dumps((d + [v])[-400:]))
            return True
        time.sleep(15)
    print(f"::warning title={LABEL} done::לא הצלחתי לקרוא את רשימת הבוצעו - {v} לא סומן")
    return False


vid = (os.environ.get("VID") or "").strip()
PL = (os.environ.get("PL") or "").strip()
if "," in vid or (not vid and PL):  # כמה סרטונים (או N אחרונים מפלייליסט, LAST) - כל אחד בריצה נפרדת, מהישן לחדש
    vids = [v for v in vid.split(",") if v]
    if not vids:
        x = urllib.request.urlopen(f"https://www.youtube.com/feeds/videos.xml?playlist_id={PL}", timeout=30).read().decode()
        ents = [(re.search(r"<published>([^<]+)", e).group(1), re.search(r"<yt:videoId>([^<]+)", e).group(1))
                for e in re.findall(r"<entry>(.*?)</entry>", x, re.S)]
        vids = [v for _, v in sorted(ents)[-int(os.environ.get("LAST") or 1):]]
    print(f"::notice title={LABEL} batch::{vids}")
    bad = 0
    for v in vids:
        bad += subprocess.run([sys.executable, __file__], env={**os.environ, "VID": v, "PL": ""}).returncode != 0
    sys.exit(1 if bad else 0)
if not vid and os.environ.get("WATCH") == "1":
    # מצב "מחכה מוכן" (20/11): הריצה מתחילה לפני שהפרק עולה, הכול כבר מותקן, ובודקת כל 20 שניות את רשימת הסרטונים
    # של הערוץ (מהיר יותר מ-RSS שמתעדכן באיחור של 5-15 דק'). כשהפרק של הערב מופיע - מורידים מיד.
    import time
    from datetime import datetime, timedelta
    from zoneinfo import ZoneInfo
    now = datetime.now(ZoneInfo("Asia/Jerusalem"))
    ev = (now - timedelta(days=1) if now.hour < 12 else now).date()  # אחרי חצות - עדיין הערב של אתמול
    dates = {ev.strftime("%d.%m.%Y"), f"{ev.day}.{ev.month}.{ev.year}", ev.strftime("%d.%m.%y"), f"{ev.day}.{ev.month}.{str(ev.year)[2:]}"}
    end = time.time() + 60 * int(os.environ.get("UNTIL") or 180)
    done0, n = done_list(), 0
    base = None  # (06/12) סרטונים מתאימים שכבר היו בערוץ בבדיקה הראשונה - כל סרטון מתאים חדש אחריהם = הפרק של הערב,
    # גם אם התאריך בכותרת שגוי (5/12 עלה בכותרת "5.10.2026" ולא נתפס עד 01:39)
    print(f"::notice title={LABEL} watch::מחכה לפרק של {ev} עד {int(os.environ.get('UNTIL') or 180)} דק'", flush=True)
    while not vid and time.time() < end:
        n += 1
        cands = []
        r = subprocess.run(["yt-dlp", "--flat-playlist", "--playlist-end", "12", "--print", "%(id)s\t%(title)s",
                            f"https://www.youtube.com/channel/{CH}/videos"], capture_output=True, text=True, timeout=90)
        cands += [l.split("\t", 1) for l in r.stdout.splitlines() if "\t" in l]
        if n % 3 == 1:  # גם ה-RSS, למקרה שהרשימה נכשלת
            try:
                x = urllib.request.urlopen(f"https://www.youtube.com/feeds/videos.xml?channel_id={CH}", timeout=30).read().decode()
                cands += [(re.search(r"<yt:videoId>([^<]+)", e).group(1), html_unescape(re.search(r"<title>([^<]+)", e).group(1)))
                          for e in re.findall(r"<entry>(.*?)</entry>", x, re.S)]
            except Exception:  # noqa: BLE001
                pass
        if n == 1:
            print(f"::notice title={LABEL} watch list::{len(cands)} סרטונים, ראשון: {(cands[0][1] if cands else (r.stderr or '')[-200:])[:90]}", flush=True)
        good = [(v, t) for v, t in cands if all(w in t for w in MATCH)]
        if base is None and (cands or n >= 3):
            base = {v for v, _ in good}
        if n % 3 == 0:  # ריצה אחרת (גיבוי ה-RSS מהשרת) כבר העלתה את הפרק של הערב? - אין מה לחכות
            done0 = done_list()
            if any(v in done0 for v, _ in good if v not in (base or set())):
                print(f"::notice title={LABEL} watch::הפרק של הערב כבר הועלה בריצה אחרת - מסיימים", flush=True)
                sys.exit(0)
        for v, t in good:
            if v in done0:
                continue
            by_date = any(d in t for d in dates)
            if by_date or (base is not None and n > 1 and v not in base):
                vid = v
                why = "" if by_date else " (חדש בערוץ - בלי תאריך הערב בכותרת)"
                print(f"::notice title={LABEL} found::{t[:80]} ({v}) אחרי {n} בדיקות{why}", flush=True)
                if CLAIM:  # מסמנים שהריצה הזו מורידה, כדי שגיבוי ה-RSS לא יעלה כפול
                    try:
                        ym("UploadTextFile", what=CLAIM, contents=json.dumps({"vid": v, "t": time.time()}))
                    except Exception:  # noqa: BLE001
                        pass
                os.environ["CLAIMED"] = "1"
                break
        if not vid:
            time.sleep(20)
    if not vid:
        print(f"::notice title={LABEL} watch::הפרק של {ev} לא עלה בזמן ההמתנה - השרת יפעיל כרגיל כשיופיע ב-RSS")
        sys.exit(0)
if not vid:  # בלי מזהה - הסרטון האחרון מהערוץ שמתאים למילים
    x = urllib.request.urlopen(f"https://www.youtube.com/feeds/videos.xml?channel_id={CH}", timeout=30).read().decode()
    for e in re.findall(r"<entry>(.*?)</entry>", x, re.S):
        t = re.search(r"<title>([^<]+)", e).group(1)
        if all(w in t for w in MATCH):
            vid = re.search(r"<yt:videoId>([^<]+)", e).group(1)
            break
TEST = os.environ.get("TEST") == "1"
if vid and CLAIM and not TEST and os.environ.get("CLAIMED") != "1":
    import time
    c = read_json(CLAIM, {})
    if c.get("vid") == vid and time.time() - float(c.get("t") or 0) < 25 * 60 and vid not in done_list():
        print(f"::notice title={LABEL} wait::ריצת ההמתנה כבר מורידה את {vid} - מחכים עד 25 דק' שתסיים", flush=True)
        while time.time() - float(c.get("t") or 0) < 25 * 60 and vid not in done_list():
            time.sleep(30)
done = done_list()  # בדיקה: מעלה לתיקיית AgentCode ולא מסמן כבוצע
if not vid or (vid in done and not TEST):
    print(f"::notice title={LABEL}::nothing to do ({vid or 'no episode'})")
    sys.exit(0)
if PLF and not TEST:  # רק דרשות מהפלייליסטים של הסדרה (לכל חומש פלייליסט), לא כל סרטון בערוץ
    pls = subprocess.run(["yt-dlp", "--flat-playlist", "--print", "%(id)s\t%(title)s",
                          f"https://www.youtube.com/channel/{CH}/playlists"], capture_output=True, text=True).stdout
    pls = [l.split("\t")[0] for l in pls.splitlines() if "\t" in l and PLF in l.split("\t", 1)[1]]
    found = None
    for pl in pls:
        ids = subprocess.run(["yt-dlp", "--flat-playlist", "--print", "%(id)s", f"https://www.youtube.com/playlist?list={pl}"],
                             capture_output=True, text=True).stdout.split()
        if vid in ids:
            found = pl
            break
    if not pls:
        print(f"::error title={LABEL}::no playlists matching {PLF} (YouTube listing failed?)")
        sys.exit(1)
    if not found:  # לא נמצא (או שעוד לא הוכנס לפלייליסט) - לא מסמנים כבוצע, השרת ינסה שוב
        print(f"::notice title={LABEL} skip::{vid} not in any of {len(pls)} '{PLF}' playlists")
        sys.exit(0)
    print(f"::notice title={LABEL} playlist::{vid} in {found}")
ok = False
errs = []
SERIES = LABEL != "PATRIOTS" and not LABEL.startswith("INTERVIEWS")  # סדרות שהשרת מפעיל שוב לבד (ytline)
WAIT = "ivr2:/AgentCode/yt_wait.json"  # {סרטון: מתי ראינו שהוא שידור מתוזמן/חי שעוד לא נגמר} - השרת לא סופר ניסיון כזה
# קודם עם עוגיות, ואם יוטיוב חוסם (403) - גם בלי עוגיות
ATTEMPTS = [(True, None), (True, "web_safari"), (True, "mweb"), (True, "tv"),
            (False, None), (False, "tv"), (False, "web_safari"), (False, "mweb"), (False, "tv_simply")]
# (16/12) סרטונים של ערוץ 14 חסומים מחוץ לישראל ("Video unavailable") - אם יש מנהרה לשרת בישראל, מנסים גם דרכה
PROXY = os.environ.get("IL_PROXY", "")
for cookies, client, proxy in [(c, k, "") for c, k in ATTEMPTS] + ([(True, None, PROXY), (True, "tv", PROXY), (False, None, PROXY)] if PROXY else []):
    if proxy and ok:
        break
    # (28/12) מספיק שניסיון אחד אמר "לא זמין" - בלי עוגיות יוטיוב מחזיר לפעמים שגיאה אחרת על אותו סרטון חסום
    if proxy and not any("unavailable" in e or "isn’t available" in e or "not available in your country" in e for e in errs[:len(ATTEMPTS)]):
        break  # לא חסימה גאוגרפית - אין טעם במנהרה
    extra = ["--extractor-args", f"youtube:player_client={client}"] if client else []
    if proxy:
        extra += ["--proxy", proxy]
    if cookies:
        extra += ["--cookies", "/tmp/cookies.txt"]
    for f in ("/tmp/raw", "/tmp/meta.txt"):
        if os.path.exists(f):
            os.remove(f)
    if SERIES:  # (28/12) שידור שרץ עכשיו - לא מורידים באמצע, מחכים שייגמר
        extra += ["--match-filters", "live_status!=is_live"]
    r = subprocess.run(["yt-dlp"] + extra + ["-f", "bestaudio/best", "-o", "/tmp/raw",
                        "--print-to-file", "%(title)s\t%(timestamp)s", "/tmp/meta.txt",
                        "--no-part", "--no-warnings", f"https://www.youtube.com/watch?v={vid}"], capture_output=True, text=True)
    if r.returncode == 0 and os.path.exists("/tmp/raw"):
        ok = True
        print(f"::notice title={LABEL} client::{client or 'default'} cookies={cookies} proxy={'IL' if proxy else 'no'}")
        break
    errs.append((r.stderr or r.stdout).strip() or "live now")
    print(f"::warning title={LABEL} {client or 'default'} cookies={cookies} proxy={'IL' if proxy else 'no'}::{errs[-1][-300:]}")
GONE = ("Video unavailable", "Private video", "has been removed", "This video is no longer available")
if not ok and SERIES and any(re.search(r"(live event|Premieres|premiere) .{0,40}(will begin|in \d|shortly|in a few)|will begin in|Premieres in|^live now$|does not pass filter", e) for e in errs):
    # (28/12) שידור מתוזמן שלא התחיל, או שרץ עכשיו - לא כישלון: השרת בודק שוב כל 3 שעות בלי לבזבז ניסיונות (עד שבוע)
    if not TEST:
        w = read_json(WAIT, {})
        w = {k: t for k, t in (w if isinstance(w, dict) else {}).items() if time.time() - float(t) < 10 * 86400}
        w.pop(vid + ":g", None)
        ym("UploadTextFile", what=WAIT, contents=json.dumps({**w, vid: time.time()}))
    print(f"::notice title={LABEL} wait::{vid} שידור מתוזמן שעוד לא נגמר - השרת יבדוק שוב בעוד 3 שעות")
    sys.exit(0)
# (31/12) תקלה רגעית: יוטיוב/הרשת לא החזירו שום תשובה על הסרטון, בלי לומר מה מצבו. אם כבר ידוע שזה שידור שממתינים לו -
# ממשיכים להמתין ולא סופרים ניסיון. ":g" = מתי התחילה התקלה; אחרי 24 שעות רצופות כאלה - כישלון גלוי כרגיל.
NOANSWER = ("Failed to extract any player response", "No player URL available")
if not ok and SERIES and not TEST and errs and all(any(g in e for g in NOANSWER) for e in errs):
    w = read_json(WAIT, {})
    w = w if isinstance(w, dict) else {}
    t0 = float(w.get(vid + ":g") or time.time())
    if time.time() - float(w.get(vid) or 0) < 86400 and time.time() - t0 < 86400:
        ym("UploadTextFile", what=WAIT, contents=json.dumps({**w, vid: time.time(), vid + ":g": t0}))
        print(f"::warning title={LABEL} wait::{vid} שידור שממתינים לו, ויוטיוב לא ענה הפעם - לא נספר, השרת יבדוק שוב בעוד 3 שעות")
        sys.exit(0)
# (28/12) "לא זמין" הוא לא בהכרח נמחק: יוטיוב עונה כך לסירוגין על סרטונים קיימים (הפטריוטים 27.12, קטע כנסת 22.12), והם סומנו בטעות כבוצע.
# הפטריוטים - ניסיונות חוזרים כאן (למטה) ואז כישלון גלוי. סדרות מהשרת (ytline: כנסת, דרשות, פודקאסטים) - לא מסמנים, והשרת מנסה שוב
# כל 3 שעות עד 8 פעמים (TRY); רק בניסיון האחרון נכשלים בגלוי. ראיונות - כמו קודם (מסמנים ומדלגים, אין להם ניסיון חוזר).
if not ok and LABEL != "PATRIOTS" and errs and all(any(g in e for g in GONE) for e in errs):
    # יוטיוב אומר במפורש שהסרטון פרטי/הוסר - אין טעם לנסות שוב; "This content isn't available" סתמי - כן
    gone = any(g in e for e in errs for g in ("Private video", "is private", "has been removed", "no longer available"))
    if gone or LABEL.startswith("INTERVIEWS"):
        if not TEST:
            mark_done(vid)
        print(f"::notice title={LABEL} skip::{vid} לא זמין ביוטיוב (נמחק/הוסתר) - מדלגים ולא מנסים שוב")
        sys.exit(0)
    if (os.environ.get("TRY") or "").isdigit() and int(os.environ["TRY"]) < 8:
        print(f"::warning title={LABEL} later::{vid} לא זמין כרגע ביוטיוב (ניסיון {os.environ['TRY']}/8) - השרת ינסה שוב בעוד 3 שעות")
        sys.exit(0)
    print(f"::error title={LABEL}::{vid} לא זמין ביוטיוב גם בניסיון האחרון - לא עלה")
    sys.exit(1)
RETRY = int(os.environ.get("RETRY") or 0)
if not ok and (os.environ.get("WATCH") == "1" or RETRY or LABEL == "PATRIOTS") and RETRY < 6:
    # (30/11) במצב "מחכה מוכן" הפרק נתפס דקה אחרי שעלה, ולפעמים יוטיוב עוד לא הכין את הפורמטים
    # ("Requested format is not available") - מחכים 2 דק' ומנסים שוב, עד 6 פעמים
    import time
    print(f"::notice title={LABEL} retry::ניסיון {RETRY + 1}/6 בעוד 2 דק'", flush=True)
    time.sleep(120)
    sys.exit(subprocess.run([sys.executable, __file__], env={**os.environ, "VID": vid, "WATCH": "", "RETRY": str(RETRY + 1)}).returncode)
if not ok:
    sys.exit(1)
intro = ""
if INTRO == "parasha":
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import parasha
    title, _, ts = (open("/tmp/meta.txt", encoding="utf-8").read().strip().splitlines() or ["\t"])[0].partition("\t")
    intro = parasha.name(title, ts if ts.isdigit() else None)
    print(f"::notice title={LABEL} intro::{title} -> {intro or '(not found)'}")
elif INTRO == "title":  # (03/12) ערוץ כנסת: הקריין אומר את כותרת הקטע לפניו
    title = (open("/tmp/meta.txt", encoding="utf-8").read().strip().splitlines() or ["\t"])[0].partition("\t")[0]
    t = re.sub(r"\|\s*הכנסת ה-?\d+", " ", title)
    for a, b in (('ח"כ', "חבר הכנסת"), ("ח״כ", "חבר הכנסת"), ('יו"ר', "יושב ראש"), ('הצ"ח', "הצעת חוק"), ('יוע"מ', "היועץ המשפטי"),
                 ('רה"מ', "ראש הממשלה"), ('יו"ש', "יהודה ושומרון"), ('ארה"ב', "ארצות הברית"), ('בג"צ', "בג״צ")):
        t = t.replace(a, b)
    t = re.sub(r"[^\w\s\-.,:?!'\"״׳()]", " ", t)
    intro = re.sub(r"\s+", " ", t.replace('"', " ").replace("״", " ")).strip(" -|")
    try:  # (11/12) כותרת מותאמת לסרטון מסוים: TITLES = {"vid": "טקסט שהקריין אומר"}
        intro = (json.loads(os.environ.get("TITLES") or "{}").get(vid) or intro).strip()
    except ValueError:
        pass
    print(f"::notice title={LABEL} intro::{intro[:100]}")
# (11/12) הקלטה ארוכה (מעל 3 שעות, למשל ישיבת ההשבעה 5:20) - 16k במקום 24k, כדי שהקובץ לא יהיה גדול מדי לימות
try:
    _dur = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", "/tmp/raw"],
                                capture_output=True, text=True, timeout=60).stdout.strip() or 0)
except Exception:  # noqa: BLE001
    _dur = 0
BR = "16k" if _dur > 3 * 3600 else "24k"
if intro:  # (14/12) שירות ההקראה של מיקרוסופט מנתק לפעמים (ConnectionClosedBeforeAudio) - 3 ניסיונות, ואם לא - בלי הקראה
    import time
    _ok = False
    for _i, _wait in enumerate((0, 15, 45)):
        time.sleep(_wait)
        try:
            _ok = subprocess.run(["edge-tts", "--voice", os.environ.get("NEWS_VOICE", "he-IL-AvriNeural"), "--rate=+0%", "--text", intro + ".",
                                  "--write-media", "/tmp/intro.mp3"], timeout=120).returncode == 0 \
                and os.path.exists("/tmp/intro.mp3") and os.path.getsize("/tmp/intro.mp3") > 1000
        except subprocess.TimeoutExpired:
            _ok = False
        if _ok:
            break
        print(f"::notice title={LABEL} tts retry::ההקראה נכשלה (ניסיון {_i + 1}/3)", flush=True)
    if not _ok:
        print(f"::warning title={LABEL} tts::ההקראה נכשלה 3 פעמים - עולה בלי כותרת מוקראת")
        intro = ""
if intro:  # קריין הקו (רמי) אומר את שם הפרשה, הפסקה קצרה, ואז הדרשה
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", "/tmp/intro.mp3", "-f", "lavfi", "-t", "0.7", "-i", "anullsrc=r=16000:cl=mono",
                    "-i", "/tmp/raw", "-filter_complex",
                    "[0:a]aresample=16000,aformat=channel_layouts=mono[a];[1:a]aformat=channel_layouts=mono[b];"
                    "[2:a]aresample=16000,aformat=channel_layouts=mono[c];[a][b][c]concat=n=3:v=0:a=1[o]",
                    "-map", "[o]", "-ac", "1", "-ar", "16000", "-b:a", BR, "/tmp/p.mp3"], check=True)
else:
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", "/tmp/raw", "-vn", "-ac", "1", "-ar", "16000", "-b:a", BR, "/tmp/p.mp3"], check=True)
if TEST:
    FOLDER = "/AgentCode"
nums = list_nums(FOLDER)
for n in ([] if TEST else nums[:max(0, len(nums) - (KEEP - 1))]):
    ym("FileAction", action="delete", what=f"ivr2:{FOLDER}/{n:03d}.wav")
if nums and nums[-1] >= 990 and not TEST:  # (03/12) לפני שנגמרים המספרים: ממספרים מחדש מ-100 (הסדר נשמר)
    for i, n in enumerate(nums):
        if n != 100 + i:
            ym("FileAction", action="move", what=f"ivr2:{FOLDER}/{n:03d}.wav", target=f"ivr2:{FOLDER}/{100 + i:03d}.wav")
    nums = list(range(100, 100 + len(nums)))
slot = f"{(nums[-1] + 1) if nums else 100:03d}"
out = subprocess.run(["curl", "-sS", "-m", "1800", "-F", f"token={KEY}", "-F", f"path=ivr2:{FOLDER}/{slot}.wav", "-F", "convertAudio=1",
                      "-F", "file=@/tmp/p.mp3;filename=p.mp3", API + "UploadFile"], capture_output=True, text=True).stdout
print(f"::notice title={LABEL} upload::{vid} -> {FOLDER}/{slot} {os.path.getsize('/tmp/p.mp3') / 1048576:.1f}MB {out[:150]}")
if '"OK"' not in out:
    sys.exit(1)
if not TEST:
    mark_done(vid)

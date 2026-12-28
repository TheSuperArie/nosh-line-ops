"""(07/12) הקלטת רצועת 19:00-20:00 של ערוץ 14 ישירות מהשידור של הערוץ (לא מיוטיוב) -> 2/2.
יוטיוב חוסם לסירוגין את ההקלטה מ-GitHub (נכשלה 3 מתוך 5 ימים), לכן הסוכן הזה רץ בשרת (IP ישראלי)
ומקליט מזרם ה-HLS של הערוץ. ההקלטה ביוטיוב (c14live ב-GitHub) נשארת כגיבוי: היא מעלה רק אם
התאריך עוד לא מסומן ב-c14live_done.json.
שיטה (כמו בשידור החי של ערוץ הכנסת): curl מושך את הפלייליסט והקטעים בעצמו, הקטעים נכתבים
לקובץ אחד (TS או fMP4 עם קטע ה-init), ובסוף ffmpeg ממיר לשמע בלבד ומעלה למספר הבא בתיקייה.
כל יום חוץ משישי (בשבת ובחג bootstrap עוצר את הסוכנים; במוצ"ש 19:00 כבר אחרי צאת שבת).
בהפעלה הראשונה: הקלטת בדיקה של דקה -> ivr2:/AgentCode/test_c14.wav. יומן: ivr2:/AgentCode/c14rec_status.txt"""
import json, os, re, subprocess, time, urllib.parse, urllib.request
from datetime import datetime, timedelta
try:
    from zoneinfo import ZoneInfo
except ImportError:  # פייתון 3.8
    from backports.zoneinfo import ZoneInfo

API = "https://www.call2all.co.il/ym/api/"
KEY = os.environ.get("YM_TOKEN", "").strip().strip("'\"").strip()
DIR = os.path.dirname(os.path.abspath(__file__))
WORK = os.path.join(DIR, "c14rec")
IL = ZoneInfo("Asia/Jerusalem")
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
SOURCES = [s for s in os.environ.get("C14_SRC", "").split() if s] or [
    "https://r.il.cdn-redge.media/livehls/oil/ch14/live/ch14/live.livx/playlist.m3u8",
]
DAYS = (6, 0, 1, 2, 3, 5)  # weekday(): ראשון=6 ... חמישי=3, מוצ"ש=5; בלי שישי (4)
START, END = os.environ.get("C14_START", "19:00"), os.environ.get("C14_END", "20:00")
LEAD, TAIL = 20, 75  # שניות לפני/אחרי (כמו בהקלטה מיוטיוב)
FOLDER, KEEP = "/2/2", 20
DONE = "ivr2:/AgentCode/c14live_done.json"
STATE = os.path.join(DIR, "c14rec_state.json")
STATUS = []
VERSION = 1  # להעלות כדי להריץ שוב את הקלטת הבדיקה


def log(*a):
    line = datetime.now(IL).strftime("%d/%m %H:%M:%S") + " " + " ".join(str(x) for x in a)
    print("[c14rec]", line, flush=True)
    STATUS.append(line)
    del STATUS[:-80]
    try:
        ym("UploadTextFile", what="ivr2:/AgentCode/c14rec_status.txt", contents="\n".join(STATUS))
    except Exception:  # noqa: BLE001
        pass


def ym(name, **p):
    p["token"] = KEY
    req = urllib.request.Request(API + name, data=urllib.parse.urlencode(p).encode())
    with urllib.request.urlopen(req, timeout=120) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


def get(url, binary=False):
    r = subprocess.run(["curl", "-sSL", "-m", "40", "-A", UA, "-H", "Referer: https://www.c14.co.il/",
                        "-w", "\n%{http_code}", url], capture_output=True)
    body, _, code = r.stdout.rpartition(b"\n")
    if r.returncode or not code.startswith(b"2"):
        raise RuntimeError(f"http {code.decode(errors='replace')} {r.stderr.decode('utf-8', 'replace')[:100]}")
    return body if binary else body.decode("utf-8", "replace")


def ffmpeg():
    ff = os.path.join(DIR, "bin", "ffmpeg")  # ה-ffmpeg הסטטי שסוכנים אחרים כבר הורידו
    if not os.path.exists(ff):
        raise RuntimeError("bin/ffmpeg missing")
    return ff


def done_list():
    try:
        with urllib.request.urlopen(API + "DownloadFile?" + urllib.parse.urlencode({"token": KEY, "path": DONE}), timeout=60) as r:
            d = json.loads(r.read().decode() or "[]")
        return d if isinstance(d, list) else []
    except Exception:  # noqa: BLE001
        return []


def media_playlist():
    """מהפלייליסט הראשי: רצועת שמע נפרדת אם יש, אחרת הגרסה בקצב הנמוך ביותר."""
    last = None
    for src in SOURCES:
        try:
            pl = get(src)
        except Exception as e:  # noqa: BLE001
            last = f"{src[:70]}: {e}"
            continue
        if "#EXTM3U" not in pl:
            last = f"{src[:70]}: not m3u8 {pl[:60]!r}"
            continue
        aud = re.findall(r'#EXT-X-MEDIA:[^\n]*TYPE=AUDIO[^\n]*URI="([^"]+)"', pl)
        if aud:
            return urllib.parse.urljoin(src, aud[0]), "audio"
        vs = re.findall(r"#EXT-X-STREAM-INF:([^\n]*)\n([^\n#][^\n]*)", pl)
        if not vs:
            return src, "single"
        bw = lambda a: int((re.search(r"BANDWIDTH=(\d+)", a) or [0, "9999999999"])[1])
        a, u = min(vs, key=lambda v: bw(v[0]))
        return urllib.parse.urljoin(src, u.strip()), f"bw={bw(a)}"
    raise RuntimeError("no working source - " + str(last))


def capture(t1, raw):
    """מושך קטעים חדשים עד t1 ומוסיף לקובץ raw. מחזיר כמה קטעים נכתבו."""
    seen, first, n, fails, init_done, url = [], True, 0, 0, False, None
    with open(raw, "ab") as out:
        while datetime.now(IL) < t1:
            try:
                if not url:
                    url, kind = media_playlist()
                    log("stream", kind, url[:110])
                pl = get(url)
                if "#EXTM3U" not in pl:
                    raise RuntimeError("not a playlist " + pl[:60])
                m = re.search(r'#EXT-X-MAP:URI="([^"]+)"', pl)
                if m and not init_done:  # fMP4: קטע ה-init פעם אחת בתחילת הקובץ
                    out.write(get(urllib.parse.urljoin(url, m.group(1)), True))
                    init_done = True
                if "#EXT-X-KEY" in pl and "METHOD=NONE" not in pl:
                    raise RuntimeError("encrypted stream (EXT-X-KEY) - not supported yet")
                segs = [ln.strip() for ln in pl.splitlines() if ln.strip() and not ln.startswith("#")]
                target = float((re.search(r"#EXT-X-TARGETDURATION:(\d+)", pl) or [0, "6"])[1])
                fails = 0
            except Exception as e:  # noqa: BLE001
                fails += 1
                log("playlist error", fails, str(e)[:150])
                url = None if fails % 3 == 0 else url
                time.sleep(10)
                continue
            new = [s for s in segs if s not in seen]
            if first:
                new, first = new[-2:], False
            for s in new:
                seen.append(s)
                try:
                    out.write(get(urllib.parse.urljoin(url, s), True))
                    n += 1
                except Exception as e:  # noqa: BLE001
                    log("segment failed", s[-40:], str(e)[:80])
            out.flush()
            del seen[:-60]
            time.sleep(max(2.0, target / 2))
    return n


def convert(raw, mp3):
    r = subprocess.run([ffmpeg(), "-y", "-hide_banner", "-loglevel", "error", "-i", raw, "-vn", "-ac", "1", "-ar", "16000",
                        "-c:a", "libmp3lame", "-b:a", "24k", mp3], capture_output=True, text=True, timeout=1800)
    if r.returncode or not os.path.exists(mp3):
        raise RuntimeError("ffmpeg rc %s %s" % (r.returncode, r.stderr[-200:]))
    out = subprocess.run([ffmpeg(), "-i", mp3], capture_output=True, text=True).stderr
    m = re.search(r"Duration: (\d+):(\d+):(\d+)", out)
    return (int(m[1]) * 3600 + int(m[2]) * 60 + int(m[3])) if m else 0


def upload(mp3, folder, slot):
    out = subprocess.run(["curl", "-sS", "-m", "1800", "-F", f"token={KEY}", "-F", f"path=ivr2:{folder}/{slot}.wav",
                          "-F", "convertAudio=1", "-F", f"file=@{mp3};filename=p.mp3", API + "UploadFile"],
                         capture_output=True, text=True).stdout
    if '"OK"' not in out:
        raise RuntimeError("upload failed " + out[:150])


def list_nums(folder, tries=60):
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


def next_slot():
    nums = list_nums(FOLDER)
    for n in nums[:max(0, len(nums) - (KEEP - 1))]:
        ym("FileAction", action="delete", what=f"ivr2:{FOLDER}/{n:03d}.wav")
    return f"{(nums[-1] + 1) if nums else 100:03d}"


def clean():
    os.makedirs(WORK, exist_ok=True)
    for f in os.listdir(WORK):
        os.remove(os.path.join(WORK, f))


def at(hm, base):
    h, m = map(int, hm.split(":"))
    return base.replace(hour=h, minute=m, second=0, microsecond=0)


def run(t0, t1, test=False):
    clean()
    raw, mp3 = os.path.join(WORK, "raw.bin"), os.path.join(WORK, "out.mp3")
    log(("TEST " if test else "") + f"recording {t0:%H:%M:%S}-{t1:%H:%M:%S}")
    while datetime.now(IL) < t0:
        time.sleep(min(30, max(1, (t0 - datetime.now(IL)).total_seconds())))
    n = capture(t1, raw)
    size = os.path.getsize(raw) if os.path.exists(raw) else 0
    if not n or size < 50000:
        raise RuntimeError(f"nothing recorded ({n} segments, {size} bytes)")
    dur = convert(raw, mp3)
    log(f"recorded {n} segments, raw {size // 1048576}MB -> {dur / 60:.1f} min, {os.path.getsize(mp3) // 1024}KB")
    if test:
        upload(mp3, "/AgentCode", "test_c14")
        log("TEST OK -> /AgentCode/test_c14.wav")
    else:
        day = t0.strftime("%Y-%m-%d")
        done = done_list()
        want = (t1 - t0).total_seconds()
        if day not in done and dur < want - 5 * 60:
            # (28/12) הקלטה עם חורים (ב-27.12 עלו 38 דק' מתוך 62, והגיבוי המלא מיוטיוב נזרק) - נותנים לגיבוי להעלות (~20:10)
            log(f"only {dur / 60:.1f} of {want / 60:.0f} min - waiting for the YouTube backup")
            end = t1 + timedelta(minutes=30)
            while datetime.now(IL) < end and day not in done:
                time.sleep(60)
                done = done_list()
            if day not in done:
                log("no backup - uploading the partial recording")
        if day in done:
            log(day, "already on the line (YouTube backup?) - not uploading")
        else:
            slot = next_slot()
            upload(mp3, FOLDER, slot)
            ym("UploadTextFile", what=DONE, contents=json.dumps((done + [day])[-30:]))
            log(f"uploaded -> {FOLDER}/{slot} ({dur / 60:.1f} min)")
    clean()


if __name__ == "__main__":
    try:
        st = json.load(open(STATE))
    except Exception:  # noqa: BLE001
        st = {}
    log(f"c14rec agent started ({START}-{END}, days {DAYS})")
    if st.get("tested") != VERSION:
        try:
            now = datetime.now(IL)
            run(now, now + timedelta(seconds=60), test=True)
        except Exception as e:  # noqa: BLE001
            log("TEST FAILED", str(e)[:250])
        st["tested"] = VERSION
        json.dump(st, open(STATE, "w"))
    while True:
        now = datetime.now(IL)
        t0, t1 = at(START, now) - timedelta(seconds=LEAD), at(END, now) + timedelta(seconds=TAIL)
        day = t0.strftime("%Y-%m-%d")
        if now.weekday() in DAYS and t0 - timedelta(minutes=2) <= now < t1 - timedelta(minutes=10) and st.get("last") != day:
            st["last"] = day
            json.dump(st, open(STATE, "w"))
            try:
                run(t0, t1)
            except Exception as e:  # noqa: BLE001
                log("RECORDING FAILED", day, str(e)[:250])
        time.sleep(20)

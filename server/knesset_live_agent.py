"""שידור חי (מדומה) של ערוץ כנסת לשלוחה 4/3 (נסתרת) - רץ בשרת, בלי רישום שידור אצל ימות.
ffmpeg מקליט את שידור ה-HLS של הערוץ (שמע בלבד) בקטעים של CHUNK דקות מיושרים לשעון,
וכל קטע שנגמר עולה לשלוחת playdir_time בשם YYMMDDHHMM = הזמן שבו הוא יתנגן
(סוף הקטע + LEAD דקות). כך המאזין שומע את הערוץ ברצף, באיחור של בערך CHUNK+LEAD דקות.
קבצים שזמנם עבר נמחקים. בשבת ובחג הסוכן נעצר (bootstrap)."""
import glob, io, json, os, platform, re, stat, subprocess, tarfile, threading, time, urllib.parse, urllib.request
from datetime import datetime, timedelta
try:
    from zoneinfo import ZoneInfo
except ImportError:  # פייתון 3.8
    from backports.zoneinfo import ZoneInfo

API = "https://www.call2all.co.il/ym/api/"
KEY = os.environ.get("YM_TOKEN", "").strip().strip("'\"").strip()
DIR = os.path.dirname(os.path.abspath(__file__))
SEG = os.path.join(DIR, "knesset_seg")
IL = ZoneInfo("Asia/Jerusalem")
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124 Safari/537.36"
FOLDER = os.environ.get("KNESSET_EXT", "/4/3")  # (14/12) עבר מ-3 (שם עכשיו פודקאסטים) ל-4/3 נסתר
CHUNK = int(os.environ.get("KNESSET_CHUNK", "2"))  # דקות בכל קובץ
LEAD = int(os.environ.get("KNESSET_LEAD", "1"))  # מרווח ביטחון להעלאה
SOURCES = [
    "https://kneset.gostreaming.tv/p2-kneset/_definst_/myStream/index.m3u8",
    "https://kneset.gostreaming.tv/p2-kneset/_definst_/myStream/playlist.m3u8",
    "https://contact.gostreaming.tv/Knesset/myStream/playlist.m3u8",
]
STATUS = []
LAST_STATUS = [0.0]


def log(*a, force=True):
    line = datetime.now(IL).strftime("%d/%m %H:%M:%S") + " " + " ".join(str(x) for x in a)
    print("[knesset]", line, flush=True)
    STATUS.append(line)
    del STATUS[:-80]
    if force or time.time() - LAST_STATUS[0] > 600:
        LAST_STATUS[0] = time.time()
        try:
            ym("UploadTextFile", what="ivr2:/AgentCode/knesset_live_status.txt", contents="\n".join(STATUS))
        except Exception:  # noqa: BLE001
            pass


def ym(name, **p):
    p["token"] = KEY
    req = urllib.request.Request(API + name, data=urllib.parse.urlencode(p).encode())
    with urllib.request.urlopen(req, timeout=120) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


def get(url):
    r = subprocess.run(["curl", "-sSL", "-m", "30", "-A", UA, url], capture_output=True)
    if r.returncode:
        raise RuntimeError(r.stderr.decode("utf-8", "replace")[:150])
    return r.stdout.decode("utf-8", "replace")


def ffmpeg():
    ff = os.path.join(DIR, "bin", "ffmpeg")  # אותו ffmpeg סטטי של שאר הסוכנים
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


def stream_url():
    """הגרסה בקצב הנמוך ביותר מהפלייליסט הראשי (פחות תעבורה - ממילא לוקחים רק שמע)."""
    for src in SOURCES:
        try:
            pl = get(src)
        except Exception as e:  # noqa: BLE001
            log("source failed", src[:60], str(e)[:100])
            continue
        if "#EXTM3U" not in pl:
            log("source not m3u8", src[:60], pl[:80].replace("\n", " "))
            continue
        vs = re.findall(r"#EXT-X-STREAM-INF:([^\n]*)\n([^\n#][^\n]*)", pl)
        if not vs:
            return src
        bw = lambda attrs: int((re.search(r"BANDWIDTH=(\d+)", attrs) or [0, "9999999999"])[1])
        attrs, u = min(vs, key=lambda v: bw(v[0]))
        u = u.strip()
        return u if u.startswith("http") else urllib.parse.urljoin(src, u)
    return None


def boundary(ts):
    """זמן פתיחת קובץ (לפי השעון) -> גבול הקטע הקרוב (כפולה של CHUNK דקות)."""
    t = datetime.strptime(ts, "%Y%m%d%H%M%S").replace(tzinfo=IL) + timedelta(seconds=30)
    t = t.replace(second=0, microsecond=0)
    return t - timedelta(minutes=t.minute % CHUNK)


def uploader(stop):
    """מעלה כל קטע שהסתיים (= כבר נפתח קטע חדש אחריו)."""
    while not stop.is_set():
        files = sorted(glob.glob(os.path.join(SEG, "*.mp3")))
        for cur, nxt in zip(files, files[1:]):
            end = boundary(os.path.basename(nxt)[:-4])
            play = end + timedelta(minutes=LEAD)
            name = play.strftime("%y%m%d%H%M")
            now = datetime.now(IL)
            try:
                size = os.path.getsize(cur)
                if size < 15000:
                    log("skip tiny segment", os.path.basename(cur), size, force=False)
                elif now > play + timedelta(minutes=CHUNK) - timedelta(seconds=20):
                    log("skip late segment", name, force=False)
                else:
                    out = subprocess.run(["curl", "-sS", "-m", "120", "-F", f"token={KEY}",
                                          "-F", f"path=ivr2:{FOLDER}/{name}.wav", "-F", "convertAudio=1",
                                          "-F", f"file=@{cur};filename={name}.mp3", API + "UploadFile"],
                                         capture_output=True, text=True).stdout
                    log(("uploaded" if '"OK"' in out else "UPLOAD FAILED " + out[:150]), name, f"{size // 1024}KB",
                        force='"OK"' not in out)
            except Exception as e:  # noqa: BLE001
                log("upload error", name, str(e)[:150])
            try:
                os.remove(cur)
            except OSError:
                pass
        stop.wait(5)


def cleanup():
    """מוחק מהשלוחה קבצים שזמן ההשמעה שלהם כבר נגמר."""
    try:
        d = ym("GetIVR2Dir", path="ivr2:" + FOLDER)
    except Exception as e:  # noqa: BLE001
        log("cleanup list failed", str(e)[:100])
        return
    now = datetime.now(IL)
    for f in d.get("files") or []:
        m = re.match(r"^(\d{10})\.(wav|mp3)$", f.get("name") or "")
        if not m:
            continue
        t = datetime.strptime(m.group(1), "%y%m%d%H%M").replace(tzinfo=IL)
        if t + timedelta(minutes=CHUNK + 3) < now:
            try:
                ym("FileAction", action="delete", what=f"ivr2:{FOLDER}/{f['name']}")
            except Exception:  # noqa: BLE001
                pass


def feed(url, p):
    """מוריד בעצמו את קטעי ה-TS מהפלייליסט החי ומזרים אותם ל-ffmpeg
    (ה-ffmpeg הסטטי בשרת נופל עם segfault כשהוא קורא HLS בעצמו)."""
    seen, first, idle = [], True, 0
    while p.poll() is None:
        try:
            pl = get(url)
            if "#EXTM3U" not in pl:
                raise RuntimeError("not a playlist: " + pl[:60].replace("\n", " "))
            segs = [ln.strip() for ln in pl.splitlines() if ln.strip() and not ln.startswith("#")]
            target = float((re.search(r"#EXT-X-TARGETDURATION:(\d+)", pl) or [0, "6"])[1])
        except Exception as e:  # noqa: BLE001
            log("playlist failed", str(e)[:100], force=False)
            segs, target = [], 6.0
        new = [x for x in segs if x not in seen]
        if first:
            new, first = new[-2:], False
        for sname in new:
            seen.append(sname)
            u = sname if sname.startswith("http") else urllib.parse.urljoin(url, sname)
            r = subprocess.run(["curl", "-sSL", "-m", "30", "-A", UA, u], capture_output=True)
            if r.returncode or len(r.stdout) < 1000:
                log("segment failed", sname[-40:], r.stderr.decode("utf-8", "replace")[:80], force=False)
                continue
            try:
                p.stdin.write(r.stdout)
                p.stdin.flush()
            except (BrokenPipeError, OSError):
                return
        del seen[:-50]
        idle = 0 if new else idle + 1
        if idle > 20:  # השידור לא מתקדם (~2 דקות) - מתחילים מחדש
            log("stream stalled - restarting")
            return
        time.sleep(max(2.0, target / 2))


def record(url):
    """ffmpeg רץ ברציפות על הזרם מ-stdin; חוזר כשמשהו נופל."""
    p = subprocess.Popen([ffmpeg(), "-hide_banner", "-loglevel", "error",
                          "-f", "mpegts", "-i", "pipe:0", "-vn", "-ac", "1", "-ar", "16000",
                          "-c:a", "libmp3lame", "-b:a", "24k",
                          "-f", "segment", "-segment_time", str(CHUNK * 60), "-segment_atclocktime", "1",
                          "-reset_timestamps", "1", "-strftime", "1",
                          os.path.join(SEG, "%Y%m%d%H%M%S.mp3")],
                         stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                         env=dict(os.environ, TZ="Asia/Jerusalem"))  # שמות הקבצים בשעון ישראל
    stop = threading.Event()

    def janitor():
        while not stop.is_set():
            cleanup()
            stop.wait(300)
    threading.Thread(target=janitor, daemon=True).start()
    try:
        feed(url, p)
    finally:
        stop.set()
        try:
            p.stdin.close()
        except OSError:
            pass
        try:
            p.wait(timeout=20)
        except subprocess.TimeoutExpired:
            p.kill()
    return p.returncode, (p.stderr.read() or b"").decode("utf-8", "replace")[-300:]


if __name__ == "__main__":
    os.makedirs(SEG, exist_ok=True)
    for f in glob.glob(os.path.join(SEG, "*")):
        os.remove(f)
    log(f"knesset live agent started -> {FOLDER} (chunk {CHUNK} min, delay ~{CHUNK + LEAD} min)")
    stop = threading.Event()
    threading.Thread(target=uploader, args=(stop,), daemon=True).start()
    fails = 0
    while True:
        try:
            url = stream_url()
            if not url:
                raise RuntimeError("no working source")
            log("recording from", url[:120])
            rc, err = record(url)
            log("ffmpeg stopped rc", rc, err.replace("\n", " | "))
            fails = 0 if rc == 0 else fails + 1
        except Exception as e:  # noqa: BLE001
            fails += 1
            log("error", str(e)[:200])
        cleanup()
        time.sleep(min(300, 10 * fails))

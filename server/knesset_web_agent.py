"""ערוץ הכנסת לאתר נווה שלום - דרך השרת (אורקל).
מושך את שידור ה-HLS של ערוץ הכנסת ומגיש אותו בשתי צורות:
  /live.mp3   - ערוץ שמע רציף (כמו רדיו), ffmpeg מקודד MP3
  /live.m3u8  - הווידאו: אותם קטעי TS של הערוץ, מוגשים מהשרת (/seg/N.ts)
החוצה זה יוצא דרך מנהרת Cloudflare (cloudflared, כתובת https://xxx.trycloudflare.com - בלי לפתוח פורטים),
והכתובת נשלחת לאתר (פונקציה knessetRelay) עם מפתח סודי מ-ivr2:/AgentCode/knesset_relay_key.txt.
משיכת השידור רצה רק כשיש צופים (נעצרת 2 דקות אחרי הבקשה האחרונה). בשבת ובחג הסוכן נעצר (bootstrap)."""
import collections, json, os, platform, re, stat, subprocess, threading, time, urllib.parse, urllib.request
from datetime import datetime
from http.server import BaseHTTPRequestHandler, HTTPServer
from socketserver import ThreadingMixIn
try:
    from zoneinfo import ZoneInfo
except ImportError:  # פייתון 3.8
    from backports.zoneinfo import ZoneInfo

API = "https://www.call2all.co.il/ym/api/"
KEY = os.environ.get("YM_TOKEN", "").strip().strip("'\"").strip()
DIR = os.path.dirname(os.path.abspath(__file__))
IL = ZoneInfo("Asia/Jerusalem")
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124 Safari/537.36"
PORT = int(os.environ.get("KNESSET_WEB_PORT", "8787"))
SITE_FN = os.environ.get("KNESSET_RELAY_FN", "https://app-2a68be0f.base44.app/functions/knessetRelay")
SOURCES = [s for s in os.environ.get("KNESSET_SRC", "").split(",") if s] or [
    "https://kneset.gostreaming.tv/p2-kneset/_definst_/myStream/chunklist.m3u8",
    "https://kneset.gostreaming.tv/p2-kneset/_definst_/myStream/index.m3u8",
]
IDLE_STOP = 120  # שניות בלי צופים -> מפסיקים למשוך
STATUS = []
LAST_STATUS = [0.0]


def log(*a, force=True):
    line = datetime.now(IL).strftime("%d/%m %H:%M:%S") + " " + " ".join(str(x) for x in a)
    print("[knesset-web]", line, flush=True)
    STATUS.append(line)
    del STATUS[:-80]
    if force or time.time() - LAST_STATUS[0] > 600:
        LAST_STATUS[0] = time.time()
        try:
            ym("UploadTextFile", what="ivr2:/AgentCode/knesset_web_status.txt", contents="\n".join(STATUS))
        except Exception:  # noqa: BLE001
            pass


def ym(name, **p):
    p["token"] = KEY
    req = urllib.request.Request(API + name, data=urllib.parse.urlencode(p).encode())
    with urllib.request.urlopen(req, timeout=120) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


def relay_key():
    try:
        r = ym("GetTextFile", what="ivr2:/AgentCode/knesset_relay_key.txt")
        return (r.get("contents") or "").strip()
    except Exception as e:  # noqa: BLE001
        log("key read failed", str(e)[:100])
        return ""


def curl(url, timeout=30):
    r = subprocess.run(["curl", "-sSL", "-m", str(timeout), "-A", UA, url], capture_output=True)
    if r.returncode:
        raise RuntimeError(r.stderr.decode("utf-8", "replace")[:150])
    return r.stdout


def binary(name, url_for):
    """מוריד ישר לקובץ (לא לזיכרון - לשירות יש מגבלת זיכרון)."""
    path = os.path.join(DIR, "bin", name)
    if not os.path.exists(path):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        arm = "aarch64" in platform.machine() or "arm" in platform.machine()
        tmp = path + ".part"
        r = subprocess.run(["curl", "-sSL", "-m", "900", "-o", tmp, url_for(arm)], capture_output=True)
        if r.returncode:
            raise RuntimeError("download %s failed: %s" % (name, r.stderr.decode("utf-8", "replace")[:150]))
        if name == "ffmpeg":
            d = tmp + ".d"
            os.makedirs(d, exist_ok=True)
            subprocess.run(["tar", "-xJf", tmp, "-C", d, "--wildcards", "*/ffmpeg"], check=True)
            found = [os.path.join(a, "ffmpeg") for a, _, fs in os.walk(d) if "ffmpeg" in fs][0]
            os.replace(found, tmp)
            subprocess.run(["rm", "-rf", d])
        os.chmod(tmp, os.stat(tmp).st_mode | stat.S_IEXEC)
        os.replace(tmp, path)
    return path


def ffmpeg():
    return binary("ffmpeg", lambda arm: "https://johnvansickle.com/ffmpeg/releases/ffmpeg-release-"
                  + ("arm64" if arm else "amd64") + "-static.tar.xz")


def cloudflared():
    return binary("cloudflared", lambda arm: "https://github.com/cloudflare/cloudflared/releases/latest/download/"
                  "cloudflared-linux-" + ("arm64" if arm else "amd64"))


# ---------------- משיכת השידור ----------------
class Live:
    def __init__(self):
        self.lock = threading.Condition()
        self.segs = collections.deque(maxlen=8)  # (seq, dur, bytes)
        self.seq = 0
        self.last_req = 0.0
        self.running = False
        self.mp3_back = collections.deque()  # התחלה מהירה למאזין חדש (~6 שניות)
        self.mp3_back_len = 0
        self.listeners = set()
        self.ff = None

    def touch(self):
        self.last_req = time.time()
        with self.lock:
            if not self.running:
                self.running = True
                threading.Thread(target=self.pull, daemon=True).start()

    # MP3: ffmpeg מקבל את קטעי ה-TS ומוציא MP3 רציף
    def start_ff(self):
        self.ff = subprocess.Popen([ffmpeg(), "-hide_banner", "-loglevel", "error", "-f", "mpegts", "-i", "pipe:0",
                                    "-vn", "-ac", "2", "-ar", "44100", "-c:a", "libmp3lame", "-b:a", "64k",
                                    "-f", "mp3", "pipe:1"],
                                   stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        threading.Thread(target=self.read_ff, args=(self.ff,), daemon=True).start()

    def read_ff(self, p):
        while True:
            b = p.stdout.read1(8192) if hasattr(p.stdout, "read1") else p.stdout.read(8192)
            if not b:
                return
            with self.lock:
                self.mp3_back.append(b)
                self.mp3_back_len += len(b)
                while self.mp3_back_len > 48000 and len(self.mp3_back) > 1:
                    self.mp3_back_len -= len(self.mp3_back.popleft())
                for q in list(self.listeners):
                    q.buf.append(b)
                    if len(q.buf) > 400:  # מאזין תקוע - מנתקים
                        self.listeners.discard(q)
                self.lock.notify_all()

    def stop_ff(self):
        p, self.ff = self.ff, None
        if p:
            try:
                p.stdin.close()
            except OSError:
                pass
            try:
                p.wait(timeout=10)
            except subprocess.TimeoutExpired:
                p.kill()

    def pull(self):
        log("viewers arrived - pulling the Knesset stream")
        seen, first, idle, src_i = [], True, 0, 0
        try:
            while time.time() - self.last_req < IDLE_STOP:
                url = SOURCES[src_i % len(SOURCES)]
                try:
                    pl = curl(url, 20).decode("utf-8", "replace")
                    if "#EXTM3U" not in pl:
                        raise RuntimeError("not a playlist: " + pl[:60].replace("\n", " "))
                    if "#EXT-X-STREAM-INF" in pl:  # רשימת-אב -> רשימת הקטעים
                        sub = [ln.strip() for ln in pl.splitlines() if ln.strip() and not ln.startswith("#")][0]
                        url = urllib.parse.urljoin(url, sub)
                        pl = curl(url, 20).decode("utf-8", "replace")
                    items = re.findall(r"#EXTINF:([\d.]+)[^\n]*\n([^\n#][^\n]*)", pl)
                    target = float((re.search(r"#EXT-X-TARGETDURATION:(\d+)", pl) or [0, "6"])[1])
                except Exception as e:  # noqa: BLE001
                    log("playlist failed", str(e)[:100], force=False)
                    src_i += 1
                    items, target = [], 6.0
                new = [(float(d), n.strip()) for d, n in items if n.strip() not in seen]
                if first and new:
                    new, first = new[-3:], False
                for dur, name in new:
                    seen.append(name)
                    try:
                        data = curl(urllib.parse.urljoin(url, name), 30)
                    except Exception as e:  # noqa: BLE001
                        log("segment failed", name[-40:], str(e)[:80], force=False)
                        continue
                    if len(data) < 1000:
                        continue
                    with self.lock:
                        self.seq += 1
                        self.segs.append((self.seq, dur, data))
                        self.lock.notify_all()
                    if self.ff is None or self.ff.poll() is not None:
                        self.start_ff()
                    try:
                        self.ff.stdin.write(data)
                        self.ff.stdin.flush()
                    except (BrokenPipeError, OSError):
                        self.stop_ff()
                del seen[:-60]
                idle = 0 if new else idle + 1
                if idle > 20:
                    log("stream stalled - reloading", force=False)
                    seen, first, idle = [], True, 0
                    src_i += 1
                time.sleep(max(2.0, target / 2))
        finally:
            self.stop_ff()
            with self.lock:
                self.running = False
                self.segs.clear()
                self.mp3_back.clear()
                self.mp3_back_len = 0
                self.lock.notify_all()
            log("no viewers for 2 minutes - stopped pulling")

    def wait_segs(self, n, timeout):
        end = time.time() + timeout
        with self.lock:
            while len(self.segs) < n and time.time() < end:
                self.lock.wait(1)
            return list(self.segs)


LIVE = Live()


class Listener:
    def __init__(self):
        self.buf = collections.deque()


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0"

    def log_message(self, *a):  # בלי לוג לכל בקשה
        pass

    def head(self, code, ctype, extra=None, length=None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Cache-Control", "no-cache, no-store")
        if length is not None:
            self.send_header("Content-Length", str(length))
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()

    def send(self, code, ctype, body, extra=None):
        self.head(code, ctype, extra, len(body))
        self.wfile.write(body)

    def do_OPTIONS(self):
        self.send(204, "text/plain", b"", {"Access-Control-Allow-Headers": "*"})

    def do_GET(self):
        path = self.path.split("?")[0]
        try:
            if path == "/status":
                with LIVE.lock:
                    body = {"ok": True, "running": LIVE.running, "segs": len(LIVE.segs), "mp3": len(LIVE.listeners)}
                self.send(200, "application/json", json.dumps(body).encode())
            elif path == "/live.mp3":
                self.mp3()
            elif path == "/live.m3u8":
                LIVE.touch()
                segs = LIVE.wait_segs(3, 25)[-6:]
                if not segs:
                    self.send(503, "text/plain", b"stream not ready")
                    return
                lines = ["#EXTM3U", "#EXT-X-VERSION:3",
                         "#EXT-X-TARGETDURATION:%d" % int(max(d for _, d, _ in segs) + 1),
                         "#EXT-X-MEDIA-SEQUENCE:%d" % segs[0][0]]
                for seq, dur, _ in segs:
                    lines += ["#EXTINF:%.3f," % dur, "seg/%d.ts" % seq]
                self.send(200, "application/vnd.apple.mpegurl", ("\n".join(lines) + "\n").encode())
            elif re.match(r"^/seg/\d+\.ts$", path):
                LIVE.touch()
                n = int(path[5:-3])
                with LIVE.lock:
                    data = next((b for s, _, b in LIVE.segs if s == n), None)
                if data is None:
                    self.send(404, "text/plain", b"gone")
                else:
                    self.send(200, "video/mp2t", data, {"Cache-Control": "public, max-age=60"})
            else:
                self.send(404, "text/plain", b"not found")
        except (BrokenPipeError, ConnectionResetError):
            pass

    def mp3(self):
        LIVE.touch()
        q = Listener()
        LIVE.wait_segs(1, 25)
        with LIVE.lock:
            q.buf.extend(LIVE.mp3_back)
            LIVE.listeners.add(q)
        self.head(200, "audio/mpeg", {"icy-name": "Knesset"})
        try:
            while True:
                LIVE.touch()
                with LIVE.lock:
                    if not q.buf:
                        LIVE.lock.wait(5)
                    chunks = list(q.buf)
                    q.buf.clear()
                    if q not in LIVE.listeners and not chunks:
                        return
                for c in chunks:
                    self.wfile.write(c)
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass
        finally:
            with LIVE.lock:
                LIVE.listeners.discard(q)


class Server(ThreadingMixIn, HTTPServer):
    daemon_threads = True
    allow_reuse_address = True


# ---------------- המנהרה + דיווח לאתר ----------------
def report(url):
    key = relay_key()
    if not key:
        log("NO RELAY KEY - put it in ivr2:/AgentCode/knesset_relay_key.txt")
        return False
    req = urllib.request.Request(SITE_FN, data=json.dumps({"key": key, "url": url}).encode(),
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            ok = r.status == 200
    except Exception as e:  # noqa: BLE001
        log("report failed", str(e)[:120])
        return False
    log("reported to site", url, force=False)
    return ok


def tunnel():
    while True:
        try:
            cf = cloudflared()
            log("cloudflared ready", os.path.getsize(cf) // 1048576, "MB")
            p = subprocess.Popen([cf, "tunnel", "--no-autoupdate", "--url", "http://127.0.0.1:%d" % PORT],
                                 stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
            url, last, started = None, 0.0, time.time()
            holder = {"url": None, "tail": []}

            def reader():
                for line in p.stderr:
                    holder["tail"] = (holder["tail"] + [line.strip()[-160:]])[-4:]
                    m = re.search(r"https://[a-z0-9-]+\.trycloudflare\.com", line)
                    if m and not holder["url"]:
                        holder["url"] = m.group(0)
            threading.Thread(target=reader, daemon=True).start()
            while p.poll() is None:
                if holder["url"] and holder["url"] != url:
                    url = holder["url"]
                    log("tunnel up", url)
                    time.sleep(8)  # שהכתובת תתחיל לעבוד
                    last = 0.0
                if not url and time.time() - started > 90:
                    log("no tunnel url after 90s:", " | ".join(holder["tail"]))
                    started = time.time() + 10 ** 9
                if url and time.time() - last > 600:
                    last = time.time() if report(url) else time.time() - 540  # נכשל -> שוב בעוד דקה
                time.sleep(5)
            log("cloudflared exited", p.returncode, "url", url, " | ".join(holder["tail"]))
        except Exception as e:  # noqa: BLE001
            log("tunnel error", str(e)[:150])
        time.sleep(20)


if __name__ == "__main__":
    import traceback
    try:
        srv = None
        for port in range(PORT, PORT + 10):  # אם הפורט תפוס - הבא בתור
            try:
                srv = Server(("127.0.0.1", port), Handler)
                PORT = port
                break
            except OSError as e:
                log("port", port, "busy:", e)
        log("knesset web agent started (port %d)" % PORT)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        tunnel()
    except Exception:  # noqa: BLE001
        log("FATAL", traceback.format_exc()[-600:])
        raise

"""ערוץ הכנסת לאתר נווה שלום - דרך השרת (אורקל).
מושך את שידור ה-HLS של ערוץ הכנסת ומגיש אותו בשתי צורות:
  /live.aac   - ערוץ שמע רציף (כמו רדיו): ה-AAC המקורי של הערוץ מחולץ מקטעי ה-TS (בלי ffmpeg - חוסך זיכרון)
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


# ---------------- חילוץ AAC מתוך MPEG-TS ----------------
def demux_aac(d):
    pmt_pid, audio_pid = -1, -1
    out, pes = [], []

    def flush():
        if not pes:
            return
        b = b"".join(pes)
        del pes[:]
        if len(b) < 9 or b[0:3] != b"\x00\x00\x01":
            return
        out.append(b[9 + b[8]:])

    for i in range(0, len(d) - 187, 188):
        if d[i] != 0x47:
            continue
        pusi = d[i + 1] & 0x40
        pid = ((d[i + 1] & 0x1f) << 8) | d[i + 2]
        afc = (d[i + 3] >> 4) & 3
        off = i + 4
        if afc & 2:
            off += 1 + d[i + 4]
        if not (afc & 1) or off >= i + 188:
            continue
        pl = d[off:i + 188]
        if pid == 0 and pusi and pmt_pid < 0:
            sct = pl[1 + pl[0]:]
            pmt_pid = ((sct[10] & 0x1f) << 8) | sct[11]
        elif pid == pmt_pid and pusi and audio_pid < 0:
            sct = pl[1 + pl[0]:]
            sec_len = ((sct[1] & 0x0f) << 8) | sct[2]
            pi_len = ((sct[10] & 0x0f) << 8) | sct[11]
            j = 12 + pi_len
            while j < 3 + sec_len - 4 and j + 4 < len(sct):
                st, ep = sct[j], ((sct[j + 1] & 0x1f) << 8) | sct[j + 2]
                il = ((sct[j + 3] & 0x0f) << 8) | sct[j + 4]
                if st == 0x0f and audio_pid < 0:
                    audio_pid = ep
                j += 5 + il
        elif pid == audio_pid:
            if pusi:
                flush()
            pes.append(pl)
    flush()
    return b"".join(out)


# ---------------- משיכת השידור ----------------
class Live:
    def __init__(self):
        self.lock = threading.Condition()
        self.segs = collections.deque(maxlen=6)  # (seq, dur, bytes)
        self.seq = 0
        self.last_req = 0.0
        self.running = False
        self.aac_back = b""
        self.listeners = set()

    def touch(self):
        self.last_req = time.time()
        with self.lock:
            if not self.running:
                self.running = True
                threading.Thread(target=self.pull, daemon=True).start()

    def push_audio(self, ts):
        aac = demux_aac(ts)
        if not aac:
            return
        with self.lock:
            self.aac_back = aac  # מאזין חדש מתחיל מהקטע האחרון (מתחיל בגבול פריים)
            for q in list(self.listeners):
                q.buf.append(aac)
                if len(q.buf) > 12:  # מאזין תקוע - מנתקים
                    self.listeners.discard(q)
            self.lock.notify_all()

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
                    try:
                        self.push_audio(data)
                    except Exception as e:  # noqa: BLE001
                        log("audio demux failed", str(e)[:100], force=False)
                del seen[:-60]
                idle = 0 if new else idle + 1
                if idle > 20:
                    log("stream stalled - reloading", force=False)
                    seen, first, idle = [], True, 0
                    src_i += 1
                time.sleep(max(2.0, target / 2))
        finally:
            with self.lock:
                self.running = False
                self.segs.clear()
                self.aac_back = b""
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
                    body = {"ok": True, "running": LIVE.running, "segs": len(LIVE.segs), "listeners": len(LIVE.listeners)}
                self.send(200, "application/json", json.dumps(body).encode())
            elif path in ("/live.aac", "/live.mp3"):
                self.audio()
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

    def audio(self):
        LIVE.touch()
        q = Listener()
        LIVE.wait_segs(1, 25)
        with LIVE.lock:
            if LIVE.aac_back:
                q.buf.append(LIVE.aac_back)
            LIVE.listeners.add(q)
        self.head(200, "audio/aac", {"icy-name": "Knesset"})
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


# ---------------- מדידה (זיכרון / מנהרה) ----------------
CF_PID = [0]


def rss(pid):
    try:
        for ln in open("/proc/%s/status" % pid):
            if ln.startswith("VmRSS"):
                return int(ln.split()[1]) // 1024
    except OSError:
        return -1
    return -1


def cgroup_mem():
    try:
        cg = open("/proc/self/cgroup").read().strip().split("\n")[-1].split(":", 2)[2]
        base = "/sys/fs/cgroup" + cg
        cur = int(open(base + "/memory.current").read()) // 1048576
        mx = open(base + "/memory.max").read().strip()
        ev = open(base + "/memory.events").read().replace("\n", " ")
        return "cgroup %sMB/%s %s" % (cur, mx if mx == "max" else str(int(mx) // 1048576) + "MB", ev)
    except Exception as e:  # noqa: BLE001
        return "cgroup ? " + str(e)[:60]


def watchdog():
    while True:
        busy = LIVE.running or LIVE.listeners
        log("mem: me %sMB cloudflared %sMB | %s | running=%s listeners=%d" % (
            rss(os.getpid()), rss(CF_PID[0]) if CF_PID[0] else "-", cgroup_mem(), LIVE.running, len(LIVE.listeners)),
            force=bool(busy))
        time.sleep(15 if busy else 300)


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
            p = subprocess.Popen([cf, "tunnel", "--no-autoupdate", "--protocol", "http2", "--url", "http://127.0.0.1:%d" % PORT],
                                 stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
            CF_PID[0] = p.pid
            url, last, started, last_chk, bad = None, 0.0, time.time(), time.time() + 30, 0
            holder = {"url": None, "tail": []}

            def reader():
                for line in p.stderr:
                    holder["tail"] = (holder["tail"] + [line.strip()[-160:]])[-4:]
                    if (" ERR " in line or " WRN " in line) and holder["url"]:
                        log("cloudflared:", line.strip()[-200:], force=False)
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
                if url and time.time() - last_chk > 60:  # בדיקה עצמית דרך האינטרנט - מנהרה תקועה מתחילים מחדש
                    last_chk = time.time()
                    ok = subprocess.run(["curl", "-s", "-m", "15", "-o", "/dev/null", "-w", "%{http_code}", url + "/status"],
                                        capture_output=True, text=True).stdout.strip() == "200"
                    bad = 0 if ok else bad + 1
                    if bad >= 3:
                        log("tunnel not answering 3 times - restarting cloudflared")
                        p.kill()
                        break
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
        threading.Thread(target=watchdog, daemon=True).start()
        tunnel()
    except Exception:  # noqa: BLE001
        log("FATAL", traceback.format_exc()[-600:])
        raise

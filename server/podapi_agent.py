"""שאלות על פרק פודקאסט - כל השיחה בשלוחת API אחת (29/12/2026, ניסוי על פרקים שב-PILOT).
במקום 8 שלוחות לכל פרק (podqa_agent): B/9 = type=api, B/4 = חזרה לפרק. B = /3/9/NM.
ימות פונה לשרת בכל שלב, והשרת מחליט מה להשמיע ומתי להקליט:
  שאלה (הקלטה) -> "אני בודק" -> צלילים קצרים עד שהתשובה מוכנה -> תשובה (כל מקש קוטע ומקליטים שוב, כוכבית חוזרת לפרק)
  -> "יש לך עוד שאלה?" -> הקלטה ... -> "ממשיכים בפרק" -> B/4.
המצב נשמר לפי מזהה השיחה, אז כמה מאזינים יכולים לשאול יחד על אותו פרק.
החוצה: מנהרת cloudflared. הכתובת משתנה בכל הפעלה ולכן הסוכן מעדכן אותה לבד ב-ext.ini. אם השרת לא עונה - ימות ממשיכה
לפי api_end_goto לשלוחות הישנות (B/6), כך שהשאלות עובדות גם אז. לא נכתבים ללוג מספרי טלפון או תוכן שאלות."""
import base64, json, os, re, secrets, subprocess, sys, threading, time, urllib.parse
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, HTTPServer
from socketserver import ThreadingMixIn

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import podqa_agent as P  # noqa: E402

PILOT = [("3", "1")]      # (סדרה, פרק) - כושר 1
PORT = int(os.environ.get("PODAPI_PORT", "8801"))
MAX_WAIT = 110            # שניות עד שמוותרים על תשובה
KEEP_S = 40 * 60          # כמה זמן זוכרים שיחה
PROMPTS = {
    "pask": P.ASK,
    "pgot": "אני בודק. כשאענה, אפשר להקיש על כל מקש ולשאול שוב.",
    "pyes": "כן, אני מקשיב.",
    "pmore": "יש לך עוד שאלה? אם הכל ברור, תגיד הכל בסדר, ונמשיך בפרק.",
    "pdone": P.DONE,
    "psorry": "סליחה, לא הצלחתי למצוא תשובה כרגע. אפשר לנסות שוב מאוחר יותר. ממשיכים בפרק.",
}
CALLS, LOCK = {}, threading.Lock()
KEYS = {"gemini": "", "t": 0.0}
_status = []


def log(*a):
    line = P.datetime.now(P.IL).strftime("%d/%m %H:%M:%S") + " " + " ".join(str(x) for x in a)
    print("[podapi]", line, flush=True)
    _status.append(re.sub(r"[^\w\s:./,-]", " ", line)[:170])
    del _status[:-60]
    try:
        P.ym("UploadTextFile", what="ivr2:/AgentCode/podapi_status.txt", contents="\n".join(_status))
    except Exception:  # noqa: BLE001
        pass


def bg(*a):
    """רישום בלי לעכב את המאזין."""
    threading.Thread(target=log, args=a, daemon=True).start()


P.log = lambda *a: print("[podapi/qa]", *a, flush=True)  # לא לדרוס את קובץ המצב של podqa_agent


def secret():
    """מפתח קבוע לשרת הזה - רק בקשות שמגיעות מהשלוחה שלנו מטופלות."""
    p = os.path.join(HERE, "podapi.key")
    if not os.path.exists(p):
        fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(secrets.token_hex(16))
    return open(p).read().strip()


def gemini_key():
    if not KEYS["gemini"] or time.time() - KEYS["t"] > 1800:
        KEYS["gemini"], KEYS["t"] = P.gemini_key() or KEYS["gemini"], time.time()
    return KEYS["gemini"]


# ---------- הקראה ----------
def pieces(t, size=220):
    out, cur = [], ""
    for s in re.split(r"(?<=[.?!:,])\s+", re.sub(r"\s+", " ", t).strip()):
        while len(s) > size:
            cut = s.rfind(" ", 0, size)
            cut = cut if cut > 0 else size
            if cur:
                out.append(cur)
                cur = ""
            out.append(s[:cut])
            s = s[cut:].strip()
        if cur and len(cur) + len(s) + 1 > size:
            out.append(cur)
            cur = ""
        cur += (" " if cur else "") + s
    return [x for x in out + [cur] if re.search(r"\w", x)]


def speak(t):
    """קטעים קצרים במקביל - מהר יותר, ועובר גם כששירות ההקראה עמוס. None אם נכשל."""
    def one(p):
        for i in range(4):
            try:
                d = P.render(p)
                if d:
                    return d
            except Exception:  # noqa: BLE001
                pass
            time.sleep(1 + i)
        return None
    ps = pieces(t)
    if not ps:
        return None
    one(ps[0]) if P._tts is None else None  # טעינת הספרייה פעם אחת לפני העבודה במקביל
    with ThreadPoolExecutor(4) as ex:
        res = list(ex.map(one, ps))
    return b"".join(res) if all(res) else None


# ---------- חשיבה ----------
def think(c, rec, first):
    """מוריד את ההקלטה, שואל את Gemini, מקריא ומעלה. התוצאה נכנסת ל-c["res"]."""
    t0, marks = time.time(), []
    n, m = c["ep"]
    res = {"done": True, "file": f"{c['dir']}/psorry", "text": ""}
    try:
        audio, err = None, None
        for i in range(4):
            try:
                audio = P.download(f"ivr2:{rec}")
                break
            except Exception as e:  # noqa: BLE001
                err = e
                time.sleep(1)
        if audio is None:
            raise err
        c["files"].append(rec)
        marks.append(f"rec {time.time() - t0:.1f}")
        if len(audio) < 8000:  # כמעט בלי הקלטה
            res = {"done": not first, "file": f"{c['dir']}/{'pask' if first else 'pdone'}", "text": "", "again": first}
            return
        try:
            q = P.to_mp3(audio, "32k", clean=True)
        except Exception:  # noqa: BLE001
            q = P.to_mp3(audio, "32k")
        key = gemini_key()
        tx = P.transcript(n, m, key, quick=True)
        prev = "".join(f"\nשאלה: {x}\nתשובה: {y}" for x, y in c["qa"][-4:])
        marks.append(f"prep {time.time() - t0:.1f}")
        raw = P.gemini([{"text": P.SYSTEM + "\n\nתמלול הפרק:\n" + (tx[:120000] or "(אין תמלול)")
                         + ("\n\nהשיחה עד עכשיו עם המאזין:" + prev if prev else "")},
                        {"inline_data": {"mime_type": "audio/mp3", "data": base64.b64encode(q).decode()}},
                        {"text": ("זו השאלה של המאזין." if first else "זו תגובת המאזין אחרי התשובה האחרונה.") + " החזר JSON כמו שנאמר."}],
                       key, json_out=True, max_tokens=1500, models=P.QMODELS, timeout=45)
        marks.append(f"gemini {time.time() - t0:.1f}")
        j = json.loads(re.sub(r"^```(json)?|```$", "", raw.strip()))
        if j.get("done") and not first:
            res = {"done": True, "file": f"{c['dir']}/pdone", "text": ""}
            return
        qa, ans = str(j.get("question") or "").strip(), re.sub(r"[*#_`>]", "", str(j.get("answer") or "").strip())
        ans = ans or "לא שמעתי טוב את השאלה. אפשר לנסות לשאול שוב."
        c["qa"].append((qa, ans))
        say = (f"שאלת: {qa.rstrip('?.! ')}. " if qa and first else "") + ans
        mp3 = speak(say)
        marks.append(f"tts {time.time() - t0:.1f}")
        if mp3:
            path = f"{c['dir']}/{c['id']}_a{c['n']}"
            r = P.upload_audio(f"ivr2:{path}.wav", mp3)
            if r.get("responseStatus") == "OK":
                c["files"].append(path + ".wav")
                res = {"done": False, "file": path, "text": ""}
        if res["done"]:  # ההקראה או ההעלאה נכשלה - ימות תקריא את הטקסט
            res = {"done": False, "file": "", "text": say}
        marks.append(f"up {time.time() - t0:.1f}")
    except Exception as e:  # noqa: BLE001
        log("think error", type(e).__name__, str(e)[:120])
    finally:
        c["res"] = res
        log("answer ready", c["dir"], "first" if first else "followup", ", ".join(marks), "total", f"{time.time() - t0:.1f}")


# ---------- תשובות לימות ----------
def name(c, kind):
    c["n"] += 1
    c["expect"], c["stage"] = f"{kind}{c['n']}", kind
    return c["expect"]


def record(c, prompt):
    v = name(c, "q")
    c["rec"] = f"{c['id']}_q{c['n']}"
    # שם, בלי ערך קיים, record, תיקייה, שם קובץ, בלי תפריט אישור, שמירה בניתוק, בלי צירוף, מינימום, מקסימום שניות
    return f"read=f-{c['dir']}/{prompt}={v},no,record,{c['dir']},{c['rec']},no,,,,40"


def tap(c, kind, msg):
    """משמיע ומחכה שנייה להקשה: כל מקש קוטע ונשלח, בלי הקשה נשלח None."""
    return f"read={msg}={name(c, kind)},no,1,1,1,No,no,no,,,1,Ok,None,,no"


def back(c, f="pdone"):
    c["stage"] = "end"
    return f"id_list_message=f-{c['dir']}/{f}&go_to_folder={c['base']}/4"


def plain(t):
    return re.sub(r"\s+", " ", re.sub(r"[.\-\"'&|=,\n]", " ", t)).strip()[:900]


def step(q):
    cid = re.sub(r"\W", "", q.get("ApiCallId", ""))[-40:]
    if not cid:
        return "go_to_folder=/"
    if q.get("hangup") == "yes":
        with LOCK:
            c = CALLS.pop(cid, None)
        if c:
            threading.Thread(target=clean, args=(c,), daemon=True).start()
        return ""
    ep = q.get("ep", "")
    with LOCK:
        c = CALLS.get(cid)
        if c and "".join(c["ep"]) != ep:
            c = None
        if c is None:
            if (ep[:1], ep[1:]) not in PILOT:
                return "go_to_folder=/"
            b = P.base(ep[:1], ep[1:])
            c = CALLS[cid] = {"id": cid, "ep": (ep[:1], ep[1:]), "base": b, "dir": b + "/9", "n": 0, "qa": [], "files": [],
                              "stage": "new", "expect": None, "res": None, "asked": False}
        c["t"] = time.time()
    val = q.get(c["expect"] or "", None)
    if c["stage"] in ("new", "end") or val is None:  # כניסה (או כניסה חוזרת באותה שיחה)
        c["asked"], c["res"] = False, None
        bg("call in", c["dir"], "open calls", len(CALLS))
        return record(c, "pask")
    if c["stage"] == "q":
        if val in ("", "None"):
            return back(c)
        rec = val if val.startswith("/") else f"{c['dir']}/{c['rec']}"
        rec += "" if rec.endswith(".wav") else ".wav"
        first, c["asked"], c["res"], c["since"] = not c["asked"], True, None, time.time()
        threading.Thread(target=think, args=(c, rec, first), daemon=True).start()
        return tap(c, "w", f"f-{c['dir']}/{'pgot' if first else 'pblip'}")
    if c["stage"] == "w":
        end = time.time() + 1.5
        while c["res"] is None and time.time() < end:
            time.sleep(0.1)
        r = c["res"]
        if r is None:
            if time.time() - c["since"] > MAX_WAIT:
                bg("gave up", c["dir"])
                return back(c, "psorry")
            return tap(c, "w", f"f-{c['dir']}/pblip")
        if r.get("again"):
            c["asked"] = False
            return record(c, "pask")
        if r["done"]:
            return back(c, r["file"].rsplit("/", 1)[1])
        return tap(c, "a", "f-" + r["file"] if r["file"] else "t-" + plain(r["text"]))
    if c["stage"] == "a":
        if val == "*":
            return back(c)
        return record(c, "pmore" if val in ("", "None") else "pyes")
    return back(c)


def clean(c):
    time.sleep(5)
    for f in c["files"] + ([f"{c['dir']}/{c['rec']}.wav"] if c.get("rec") else []):
        try:
            P.ym("FileAction", action="delete", what="ivr2:" + f)
        except Exception:  # noqa: BLE001
            pass


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    timeout = 60

    def log_message(self, *a):
        pass

    def out(self, body, code=200):
        b = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def run(self, raw):
        path, _, qs = self.path.partition("?")
        if path == "/status":
            return self.out("ok")
        q = {k: v[-1] for k, v in urllib.parse.parse_qs((qs + "&" + raw).strip("&"), keep_blank_values=True).items()}
        if path != "/api" or not secrets.compare_digest(q.get("k", "").encode(), SECRET.encode()):
            return self.out("no", 403)
        t = time.time()
        try:
            r = step(q)
        except Exception as e:  # noqa: BLE001
            bg("step error", type(e).__name__, str(e)[:120])
            return self.out("error", 500)  # ימות -> api_end_goto -> השלוחות הישנות
        if time.time() - t > 3:
            bg("slow step", f"{time.time() - t:.1f}")
        self.out(r)

    def do_GET(self):
        self.run("")

    def do_POST(self):
        n = min(int(self.headers.get("Content-Length") or 0), 65536)
        self.run(self.rfile.read(n).decode("utf-8", "replace"))


class Server(ThreadingMixIn, HTTPServer):
    daemon_threads = True
    allow_reuse_address = True


# ---------- שלוחות ----------
def blip():
    """3 שניות מתוך צלילי ההמתנה - כדי שהתשובה תתחיל מיד כשהיא מוכנה."""
    d = P.download("ivr2:/7/4/000.wav")
    src, dst = os.path.join(HERE, "blip_in.wav"), os.path.join(HERE, "blip.mp3")
    open(src, "wb").write(d)
    subprocess.run([P.ffmpeg(), "-y", "-loglevel", "error", "-t", "3", "-i", src, "-ac", "1", "-ar", "16000", "-b:a", "24k", dst],
                   check=True, timeout=120)
    return open(dst, "rb").read()


def setup(n, m, url):
    b = P.base(n, m)
    d = b + "/9"
    _, sub, _ = P.listing(b)
    if "4" not in (sub or []):
        raise RuntimeError("אין שלוחת חזרה עדיין")
    if "9" not in sub:
        P.ym("UpdateExtension", path=f"ivr2:{d}", type="api")
    _, _, have = P.listing(d)
    for f, t in PROMPTS.items():
        if f + ".wav" not in have:
            a = speak(t)
            if not a:
                raise RuntimeError("הקראה נכשלה " + f)
            P.upload_audio(f"ivr2:{d}/{f}.wav", a)
    if "pblip.wav" not in have:
        P.upload_audio(f"ivr2:{d}/pblip.wav", blip())
    for f in ("M1005.wav", "M1607.wav"):  # "סוף הודעות" / "אין תשובה מהשרת" - בשקט
        if f not in have:
            P.upload_audio(f"ivr2:{d}/{f}", P.silence(), "s.wav", convert=False)
    for f in have:  # שאריות של שיחות שנקטעו כשהסוכן הופעל מחדש
        if re.match(r"^\w+_[qa]\d+\.wav$", f) and not any(f.startswith(k) for k in CALLS):
            P.ym("FileAction", action="delete", what=f"ivr2:{d}/{f}")
    ini = (f"type=api\ntitle=שיחת שאלות על פרק {n}/{m}\napi_link={url}/api\napi_url_post=yes\napi_add_0=ep={n}{m}\napi_add_1=k={SECRET}\n"
           f"api_end_goto={b}/6\napi_log=no\nsay_api_answer=no")
    r = P.ym("UploadTextFile", what=f"ivr2:{d}/ext.ini", contents=ini)
    if r.get("responseStatus") != "OK" or url not in P.text(f"ivr2:{d}/ext.ini"):
        raise RuntimeError("ext.ini לא נשמר")
    ep = f"ivr2:/3/{n}/{m}/ext.ini"
    cur = P.text(ep)
    new = re.sub(r"(?m)^playfile_control_play_0_goto=.*$", f"playfile_control_play_0_goto={d}", cur)
    if cur and new != cur:
        P.ym("UploadTextFile", what=ep, contents=new)
        log("key 0 of", f"/3/{n}/{m}", "goes to", d)


def tunnel():
    import knesset_web_agent as K
    while True:
        p = None
        try:
            p = subprocess.Popen([K.cloudflared(), "tunnel", "--no-autoupdate", "--protocol", "http2", "--url", f"http://127.0.0.1:{PORT}"],
                                 stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
            box = {"url": None}

            def reader(f=p.stderr, box=box):
                for line in f:
                    g = re.search(r"https://[a-z0-9-]+\.trycloudflare\.com", line)
                    if g and not box["url"]:
                        box["url"] = g.group(0)
            threading.Thread(target=reader, daemon=True).start()
            t0, live, bad, fresh = time.time(), set(), 0, False
            while p.poll() is None:
                time.sleep(5)
                url = box["url"]
                if not url:
                    if time.time() - t0 > 120:
                        raise RuntimeError("no tunnel url")
                    continue
                if fresh and time.time() - t0 < 60:
                    continue
                t0 = time.time()
                ok = subprocess.run(["curl", "-s", "-m", "15", url + "/status"], capture_output=True, text=True).stdout.strip() == "ok"
                bad = 0 if ok else bad + 1
                if bad >= 8:
                    raise RuntimeError("tunnel not answering")
                if not ok:
                    fresh = False
                    continue
                fresh = True
                for n, m in PILOT:
                    if (n, m) not in live:
                        try:
                            setup(n, m, url)
                            live.add((n, m))
                            log("ready", P.base(n, m) + "/9")
                        except Exception as e:  # noqa: BLE001
                            log("setup error", n, m, str(e)[:140])
                now = time.time()
                with LOCK:
                    old = [CALLS.pop(k) for k in [k for k, c in CALLS.items() if now - c["t"] > KEEP_S]]
                for c in old:
                    clean(c)
            raise RuntimeError("cloudflared exited")
        except Exception as e:  # noqa: BLE001
            log("tunnel", str(e)[:140])
        finally:
            if p and p.poll() is None:
                p.kill()
        time.sleep(15)


if __name__ == "__main__":
    SECRET = secret()
    srv = None
    for port in range(PORT, PORT + 10):
        try:
            srv = Server(("127.0.0.1", port), Handler)
            PORT = port
            break
        except OSError:
            pass
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    log("started port", PORT, "gemini key", "yes" if gemini_key() else "NO")
    tunnel()

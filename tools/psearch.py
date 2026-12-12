"""חיפוש אישי בקו (שלוחה 7) - 13/12/2026. מופעל מ-psearch_agent בשרת (אירוע psearch).
1. מוריד את ההקלטה (SRC) ומתמלל בעברית (faster-whisper, מודל ivrit-ai; גיבוי: small).
2. MODE=pod: מחפש פודקאסט במאגר של אפל (iTunes, בלי מפתח) -> הפיד -> 3 הפרקים האחרונים (MP3 ישיר).
   MODE=yt: חיפוש ביוטיוב -> 3 התוצאות הראשונות (בלי שידורים חיים/שורטס) -> הורדה דרך tools/patriots.py.
   פודקאסט שלא נמצא -> מחפשים ביוטיוב.
3. כל תוצאה עולה לשלוחה OUT (ברירת מחדל 7/3, start=min) עם הקריין שאומר את השם לפניה; הכי טובה עולה ראשונה ומתנגנת
   מיד - המאזין מחכה בלולאה 7/5 (הודעה) -> 7/4 (צלילי המתנה) -> 7/3 (ריק = חזרה ל-7/4) עד שהיא עולה.
MODE=setup: יוצר את קבצי ההמתנה (7/5/000 הודעה, 7/4/000 צלילים).
המאגר ציבורי: לא מדפיסים ללוג את מה שחיפשו (רק בבדיקה עם TEXT)."""
import difflib, email.utils, html, json, os, re, subprocess, sys, urllib.parse, urllib.request
API = "https://www.call2all.co.il/ym/api/"
KEY = os.environ["YM_TOKEN"].strip()
MODE = (os.environ.get("MODE") or "pod").strip()
SRC = (os.environ.get("SRC") or "").strip()
TEXT = (os.environ.get("TEXT") or "").strip()  # בדיקה: טקסט במקום הקלטה
OUT = (os.environ.get("OUT") or "/7/3").strip()
KEEP = int(os.environ.get("KEEP") or 15)
N = int(os.environ.get("N") or 3)
VOICE = os.environ.get("NEWS_VOICE", "he-IL-AvriNeural")
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124 Safari/537.36"
HERE = os.path.dirname(os.path.abspath(__file__))


def note(title, msg):
    print(f"::notice title={title}::{msg}", flush=True)


def ym(name, **p):
    p["token"] = KEY
    with urllib.request.urlopen(urllib.request.Request(API + name, data=urllib.parse.urlencode(p).encode()), timeout=120) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


def get(url, timeout=40):
    return urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": UA}), timeout=timeout).read()


def say(text, path):
    subprocess.run(["edge-tts", "--voice", VOICE, "--rate=+0%", "--text", text, "--write-media", path], check=True, timeout=120)


def clean(t):
    t = html.unescape(t or "")
    t = re.sub(r"<[^>]+>", " ", t)
    t = re.sub(r"#\S+", " ", t)
    t = re.sub(r"[^\w\s\-.,:?!'\"״׳()]", " ", t)
    return re.sub(r"\s+", " ", t.replace("|", " ")).strip(" -.")


def upload(mp3):
    d = ym("GetIVR2Dir", path="ivr2:" + OUT)
    nums = sorted(int(m.group(1)) for f in d.get("files") or [] if (m := re.match(r"^(\d{3})\.wav$", f.get("name", ""))))
    for n in nums[:max(0, len(nums) - (KEEP - 1))]:
        ym("FileAction", action="delete", what=f"ivr2:{OUT}/{n:03d}.wav")
    if nums and nums[-1] >= 990:
        for i, n in enumerate(nums):
            if n != 100 + i:
                ym("FileAction", action="move", what=f"ivr2:{OUT}/{n:03d}.wav", target=f"ivr2:{OUT}/{100 + i:03d}.wav")
        nums = list(range(100, 100 + len(nums)))
    slot = f"{(nums[-1] + 1) if nums else 100:03d}"
    out = subprocess.run(["curl", "-sS", "-m", "1800", "-F", f"token={KEY}", "-F", f"path=ivr2:{OUT}/{slot}.wav", "-F", "convertAudio=1",
                          "-F", f"file=@{mp3};filename=p.mp3", API + "UploadFile"], capture_output=True, text=True).stdout
    note("PSEARCH upload", f"{OUT}/{slot} {os.path.getsize(mp3) / 1048576:.1f}MB {out[:120]}")
    return '"OK"' in out


def message(text):
    """הודעה קצרה בלבד (לא מצאתי / לא שמעתי) - עולה לשלוחת התוצאות."""
    say(text, "/tmp/msg.mp3")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", "/tmp/msg.mp3", "-ac", "1", "-ar", "16000", "-b:a", "24k", "/tmp/m.mp3"], check=True)
    upload("/tmp/m.mp3")


def with_intro(intro, src, dst):
    try:
        dur = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", src],
                                   capture_output=True, text=True, timeout=60).stdout.strip() or 0)
    except Exception:  # noqa: BLE001
        dur = 0
    br = "16k" if dur > 3 * 3600 else "24k"
    say(intro + ".", "/tmp/intro.mp3")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", "/tmp/intro.mp3", "-f", "lavfi", "-t", "0.7", "-i", "anullsrc=r=16000:cl=mono",
                    "-i", src, "-filter_complex",
                    "[0:a]aresample=16000,aformat=channel_layouts=mono[a];[1:a]aformat=channel_layouts=mono[b];"
                    "[2:a]aresample=16000,aformat=channel_layouts=mono[c];[a][b][c]concat=n=3:v=0:a=1[o]",
                    "-map", "[o]", "-ac", "1", "-ar", "16000", "-b:a", br, dst], check=True)


# ---------- 1. מה ביקשו ----------
def transcribe(path):
    import numpy as np
    from faster_whisper import WhisperModel
    # מפענחים בעצמנו עם ffmpeg (ה-PyAV החדש לא תואם לפענוח של faster-whisper: metadata_errors)
    raw = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", path, "-ac", "1", "-ar", "16000", "-f", "f32le", "-"],
                         capture_output=True, check=True).stdout
    audio = np.frombuffer(raw, dtype=np.float32)
    for name in ("ivrit-ai/whisper-large-v3-turbo-ct2", "small"):
        try:
            m = WhisperModel(name, device="cpu", compute_type="int8", cpu_threads=os.cpu_count() or 4)
            segs, _ = m.transcribe(audio, language="he", beam_size=5, vad_filter=True)
            t = " ".join(s.text for s in segs).strip()
            note("PSEARCH stt", f"model {name}, {len(t)} chars")
            return t
        except Exception as e:  # noqa: BLE001
            print(f"::warning title=PSEARCH stt {name}::{str(e)[:300]}", flush=True)
    return ""


if MODE == "fail":  # הריצה נכשלה - שהמאזין לא יחכה לנצח בלולאת ההמתנה
    message("משהו השתבש בחיפוש. נסה שוב בעוד רגע.")
    sys.exit(0)
if MODE == "setup":
    import numpy as np
    sr, t = 16000, np.arange(int(16000 * 0.18)) / 16000
    blip = (np.sin(2 * np.pi * 660 * t) * np.sin(np.pi * t / 0.18) * 0.12).astype(np.float32)
    beat = np.concatenate([blip, np.zeros(int(sr * 1.8) - len(blip), np.float32)])
    pcm = np.tile(beat, 8)  # ~14 שנ' של צליל רך כל 1.8 שנ'
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "f32le", "-ar", "16000", "-ac", "1", "-i", "-",
                    "-ac", "1", "-ar", "16000", "-b:a", "32k", "/tmp/wait.mp3"], input=pcm.tobytes(), check=True)
    say("מחפש. זה לוקח בערך דקה, וההשמעה תתחיל לבד.", "/tmp/w.mp3")
    for mp3, path in (("/tmp/wait.mp3", "/7/4/000.wav"), ("/tmp/w.mp3", "/7/5/000.wav")):
        out = subprocess.run(["curl", "-sS", "-F", f"token={KEY}", "-F", f"path=ivr2:{path}", "-F", "convertAudio=1",
                              "-F", f"file=@{mp3};filename=p.mp3", API + "UploadFile"], capture_output=True, text=True).stdout
        note("PSEARCH setup", f"{path} {out[:100]}")
    sys.exit(0)
if TEXT.startswith("say:"):  # בדיקת תמלול: הקריין אומר את הטקסט, ואז מתמללים אותו
    say(TEXT[4:], "/tmp/q.mp3")
    q = transcribe("/tmp/q.mp3")
    note("PSEARCH test stt", f"{TEXT[4:]} -> {q}")
elif TEXT:
    q = TEXT
    note("PSEARCH test", f"{MODE}: {q}")
else:
    qs = urllib.parse.urlencode({"token": KEY, "path": SRC})
    data = get(API + "DownloadFile?" + qs, 120)
    if data[:1] == b"{":
        print(f"::error title=PSEARCH::recording not found: {data[:150]!r}")
        sys.exit(1)
    open("/tmp/q.wav", "wb").write(data)
    q = transcribe("/tmp/q.wav")
    ym("FileAction", action="delete", what=SRC)
q = re.sub(r"[^\w\s'\"״׳-]", " ", q)
q = re.sub(r"\b(סולמית|פודקאסט של|הפודקאסט|פודקאסט)\b", " ", q) if MODE == "pod" else q
q = re.sub(r"\s+", " ", q).strip()
if len(q) < 2:
    message("לא הצלחתי לשמוע מה ביקשת. נסה שוב, ודבר קרוב לטלפון.")
    sys.exit(0)


def norm(s):
    return re.sub(r"[^\w]", "", (s or "").lower())


# ---------- 2א. פודקאסט ----------
def podcast():
    best = None
    for country in ("IL", "US"):
        try:
            res = json.loads(get("https://itunes.apple.com/search?" + urllib.parse.urlencode(
                {"term": q, "media": "podcast", "country": country, "limit": 15})).decode()).get("results") or []
        except Exception as e:  # noqa: BLE001
            print(f"::warning title=PSEARCH itunes {country}::{str(e)[:200]}")
            continue
        for i, r in enumerate(res):
            if not r.get("feedUrl"):
                continue
            name = r.get("collectionName") or ""
            sc = difflib.SequenceMatcher(None, norm(q), norm(name)).ratio()
            sc += 0.25 * sum(w in name for w in q.split()) / max(1, len(q.split()))
            sc += 0.1 * difflib.SequenceMatcher(None, norm(q), norm(r.get("artistName"))).ratio() - 0.015 * i
            if not best or sc > best[0]:
                best = (sc, name, r["feedUrl"])
        if best and best[0] >= 0.45:
            break
    if not best or best[0] < 0.3:
        note("PSEARCH pod", f"no podcast match (best {best[0] if best else 0:.2f})")
        return False
    sc, name, feed = best
    note("PSEARCH pod", f"match score {sc:.2f}")
    x = get(feed, 60).decode("utf-8", "replace")
    eps = []
    for it in re.findall(r"<item\b.*?</item>", x, re.S):
        enc = re.search(r"<enclosure[^>]+url=[\"']([^\"']+)", it)
        if not enc:
            continue
        t = re.search(r"<title>(.*?)</title>", it, re.S)
        t = re.sub(r"^<!\[CDATA\[|\]\]>$", "", t.group(1).strip()) if t else ""
        pd = re.search(r"<pubDate>(.*?)</pubDate>", it, re.S)
        try:
            ts = email.utils.parsedate_to_datetime(pd.group(1).strip()).timestamp() if pd else 0
        except Exception:  # noqa: BLE001
            ts = 0
        eps.append((ts, clean(t), html.unescape(enc.group(1))))
    eps = sorted(eps, key=lambda e: -e[0])[:N]
    if not eps:
        message(f"מצאתי את הפודקאסט {clean(name)}, אבל אין בו פרקים להשמעה.")
        return True
    up = 0
    for i, (ts, t, url) in enumerate(eps):  # החדש ביותר עולה ראשון ומתנגן מיד (7/3 מתנגנת מהנמוך לגבוה)
        r = subprocess.run(["curl", "-sSL", "-A", UA, "-m", "1200", "-o", "/tmp/ep", url], capture_output=True, text=True)
        if r.returncode or os.path.getsize("/tmp/ep") < 20000:
            print(f"::warning title=PSEARCH ep::download failed {r.stderr[:200]}")
            continue
        intro = f"{clean(name)}. {t}"
        if i == 0:
            intro = f"חיפשת: {q}. הפרק האחרון של {intro}"
        with_intro(intro, "/tmp/ep", "/tmp/p.mp3")
        up += upload("/tmp/p.mp3")
    note("PSEARCH pod", f"uploaded {up}/{len(eps)}")
    return True


# ---------- 2ב. יוטיוב ----------
def youtube(qq):
    r = subprocess.run(["yt-dlp", "--cookies", "/tmp/cookies.txt", "--flat-playlist", "--no-warnings",
                        "--print", "%(id)s\t%(duration)s\t%(live_status)s\t%(title)s", f"ytsearch12:{qq}"],
                       capture_output=True, text=True, timeout=180)
    hits = []
    for line in r.stdout.splitlines():
        p = line.split("\t", 3)
        if len(p) < 4:
            continue
        vid, dur, live, title = p
        try:
            dur = float(dur)
        except ValueError:
            continue
        if live in ("is_live", "is_upcoming") or not (60 <= dur <= 5 * 3600) or vid in [h[0] for h in hits]:
            continue
        hits.append((vid, title))
        if len(hits) >= N:
            break
    note("PSEARCH yt", f"{len(hits)} results")
    if not hits:
        message(f"לא מצאתי ביוטיוב תוצאות עבור {q}.")
        return
    titles = {v: clean(t) for v, t in hits}
    titles[hits[0][0]] = f"חיפשת: {q}. התוצאה הראשונה: {clean(hits[0][1])}"
    ym("UploadTextFile", what="ivr2:/AgentCode/psearch_done.json", contents="[]")
    env = {**os.environ, "VID": ",".join(v for v, _ in hits), "FOLDER": OUT, "KEEP": str(KEEP), "PL": "",
           "DONE": "ivr2:/AgentCode/psearch_done.json", "INTRO": "title", "TITLES": json.dumps(titles, ensure_ascii=False),
           "LABEL": "PSEARCH", "TEST": "", "WATCH": "", "PLF": ""}
    if len(hits) == 1:
        env["VID"] = hits[0][0]
    rc = subprocess.run([sys.executable, os.path.join(HERE, "patriots.py")], env=env).returncode
    if rc:
        print("::warning title=PSEARCH yt::some downloads failed")


if MODE == "pod":
    if not podcast():
        note("PSEARCH", "podcast not found - trying YouTube")
        youtube(q + " פודקאסט")
else:
    youtube(q)

"""חיפוש אישי בקו (שלוחה 7) - 13/12/2026. מופעל מ-psearch_agent בשרת (אירוע psearch).
1. מוריד את ההקלטה (SRC) ומתמלל בעברית (faster-whisper, מודל ivrit-ai; גיבוי: small).
2. MODE=pod: מחפש פודקאסט במאגר של אפל (iTunes, בלי מפתח) -> הפיד -> 5 הפרקים האחרונים (MP3 ישיר).
   MODE=yt: חיפוש ביוטיוב -> 5 התוצאות הראשונות (בלי שידורים חיים/שורטס). פודקאסט שלא נמצא -> מחפשים ביוטיוב.
3. ברגע שיש שמות: מקריאים את 5 האפשרויות (7/3/M1000 = תפריט) ומעלים "שער" (7/8/000) - המאזין שחיכה בלולאה
   7/5 -> 7/4 -> 7/8 (ריק = חזרה ל-7/4) שומע "מצאתי" ונכנס לתפריט. בינתיים כל 5 התוצאות יורדות במקביל, כל אחת
   ל-7/3/<מספר>/000.wav. בחר מספר שעוד לא ירד -> 7/6/<מספר> (צלילי המתנה) ושוב 7/3/<מספר> עד שהוא עולה.
MODE=setup: יוצר את קבצי ההמתנה (7/5/000 הודעה, 7/4/000 + 7/6/1-5/000 צלילים). MODE=fail: הודעת כישלון.
המאגר ציבורי: לא מדפיסים ללוג את מה שחיפשו (רק בבדיקה עם TEXT)."""
import difflib, email.utils, html, json, os, re, subprocess, sys, threading, urllib.parse, urllib.request
API = "https://www.call2all.co.il/ym/api/"
KEY = os.environ["YM_TOKEN"].strip()
MODE = (os.environ.get("MODE") or "pod").strip()
SRC = (os.environ.get("SRC") or "").strip()
TEXT = (os.environ.get("TEXT") or "").strip()  # בדיקה: טקסט במקום הקלטה
MENU = "/7/3"   # תפריט הבחירה; כל תוצאה בתת-שלוחה 1-5
GATE = "/7/8"   # קובץ "מצאתי" - קיים רק כשהתפריט מוכן
N = int(os.environ.get("N") or 5)
VOICE = os.environ.get("NEWS_VOICE", "he-IL-AvriNeural")
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124 Safari/537.36"


def note(title, msg):
    print(f"::notice title={title}::{msg}", flush=True)


def ym(name, **p):
    p["token"] = KEY
    with urllib.request.urlopen(urllib.request.Request(API + name, data=urllib.parse.urlencode(p).encode()), timeout=120) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


def get(url, timeout=40):
    return urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": UA}), timeout=timeout).read()


def say(text, path, rate="+0%"):
    for _ in range(3):
        if subprocess.run(["edge-tts", "--voice", VOICE, f"--rate={rate}", "--text", text, "--write-media", path],
                          timeout=120).returncode == 0:
            return
    raise RuntimeError("edge-tts failed")


def clean(t):
    t = html.unescape(t or "")
    t = re.sub(r"<[^>]+>", " ", t)
    t = re.sub(r"#\S+", " ", t)
    t = re.sub(r"[^\w\s\-.,:?!'\"״׳()]", " ", t)
    return re.sub(r"\s+", " ", t.replace("|", " ")).strip(" -.")


def short(t, words=12):
    w = clean(t).split()
    return " ".join(w[:words]) + (" ..." if len(w) > words else "")


def put(mp3, path):
    """מעלה קובץ שמע לנתיב קבוע בקו (ימות ממיר ל-wav)."""
    out = subprocess.run(["curl", "-sS", "-m", "1800", "-F", f"token={KEY}", "-F", f"path=ivr2:{path}", "-F", "convertAudio=1",
                          "-F", f"file=@{mp3};filename=p.mp3", API + "UploadFile"], capture_output=True, text=True).stdout
    note("PSEARCH upload", f"{path} {os.path.getsize(mp3) / 1048576:.1f}MB {out[:80]}")
    return '"OK"' in out


def tts_mp3(text, dst, rate="+0%"):
    say(text, dst + ".raw.mp3", rate)
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", dst + ".raw.mp3", "-ac", "1", "-ar", "16000", "-b:a", "32k", dst], check=True)


def message(text):
    """אין תוצאות / לא שמעתי / נכשל: השער אומר את ההודעה, והתפריט חוזר עליה."""
    tts_mp3(text, "/tmp/m.mp3")
    put("/tmp/m.mp3", MENU + "/M1000.wav")
    put("/tmp/m.mp3", GATE + "/000.wav")


def with_intro(intro, src, dst):
    try:
        dur = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", src],
                                   capture_output=True, text=True, timeout=60).stdout.strip() or 0)
    except Exception:  # noqa: BLE001
        dur = 0
    br = "16k" if dur > 3 * 3600 else "24k"
    say(intro + ".", dst + ".intro.mp3")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", dst + ".intro.mp3", "-f", "lavfi", "-t", "0.7", "-i", "anullsrc=r=16000:cl=mono",
                    "-i", src, "-filter_complex",
                    "[0:a]aresample=16000,aformat=channel_layouts=mono[a];[1:a]aformat=channel_layouts=mono[b];"
                    "[2:a]aresample=16000,aformat=channel_layouts=mono[c];[a][b][c]concat=n=3:v=0:a=1[o]",
                    "-map", "[o]", "-ac", "1", "-ar", "16000", "-b:a", br, dst], check=True)


def present(header, items, parallel=True):
    """items = [(title, fetch_fn)]: מקריא את האפשרויות, פותח את השער, ומוריד את כולן (פודקאסט במקביל; יוטיוב אחד-אחד,
    כי 5 הורדות בבת אחת = "This content isn't available" - הגבלה של יוטיוב)."""
    lines = [header] + [f"{i}: {short(t)}." for i, (t, _) in enumerate(items, 1)] + ["הקישו את מספר הבחירה."]
    tts_mp3(" ".join(lines), "/tmp/menu.mp3", "+5%")
    put("/tmp/menu.mp3", MENU + "/M1000.wav")
    tts_mp3("מצאתי.", "/tmp/gate.mp3")
    put("/tmp/gate.mp3", GATE + "/000.wav")
    note("PSEARCH menu", f"{len(items)} options ready")
    res = {}

    def work(i, title, fetch):
        raw = f"/tmp/r{i}"
        try:
            if fetch(raw):
                with_intro(clean(title), raw, f"/tmp/o{i}.mp3")
                res[i] = put(f"/tmp/o{i}.mp3", f"{MENU}/{i}/000.wav")
        except Exception as e:  # noqa: BLE001
            print(f"::warning title=PSEARCH item {i}::{str(e)[:300]}", flush=True)
        if not res.get(i):  # לא הצליח - שהמאזין לא יחכה לנצח על המספר הזה
            tts_mp3("את האפשרות הזו לא הצלחתי להוריד. בחרו מספר אחר.", f"/tmp/f{i}.mp3")
            put(f"/tmp/f{i}.mp3", f"{MENU}/{i}/000.wav")
    if parallel:
        ts = [threading.Thread(target=work, args=(i, t, f)) for i, (t, f) in enumerate(items, 1)]
        for t in ts:
            t.start()
        for t in ts:
            t.join()
    else:
        for i, (t, f) in enumerate(items, 1):
            work(i, t, f)
    note("PSEARCH done", f"{sum(1 for v in res.values() if v)}/{len(items)} downloaded")


# ---------- MODE: fail / setup ----------
if MODE == "fail":  # הריצה נכשלה - שהמאזין לא יחכה לנצח בלולאת ההמתנה
    message("משהו השתבש בחיפוש. לחזרה הקישו כוכבית, ונסו שוב.")
    sys.exit(0)
if MODE == "setup":
    import numpy as np
    sr, t = 16000, np.arange(int(16000 * 0.18)) / 16000
    blip = (np.sin(2 * np.pi * 660 * t) * np.sin(np.pi * t / 0.18) * 0.12).astype(np.float32)
    beat = np.concatenate([blip, np.zeros(int(sr * 1.8) - len(blip), np.float32)])
    for name, reps in (("/tmp/wait.mp3", 8), ("/tmp/wait_s.mp3", 3)):  # 14 שנ' לחיפוש, 5 שנ' לתוצאה שעוד יורדת
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "f32le", "-ar", "16000", "-ac", "1", "-i", "-",
                        "-ac", "1", "-ar", "16000", "-b:a", "32k", name], input=np.tile(beat, reps).tobytes(), check=True)
    tts_mp3("מחפש. עוד כדקה אקריא את האפשרויות.", "/tmp/w.mp3")
    put("/tmp/w.mp3", "/7/5/000.wav")
    put("/tmp/wait.mp3", "/7/4/000.wav")
    tts_mp3("עוד רגע, זה יורד.", "/tmp/ws.mp3")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", "/tmp/ws.mp3", "-i", "/tmp/wait_s.mp3", "-filter_complex",
                    "[0:a][1:a]concat=n=2:v=0:a=1[o]", "-map", "[o]", "-ac", "1", "-ar", "16000", "-b:a", "32k", "/tmp/ws2.mp3"], check=True)
    for i in range(1, 6):
        put("/tmp/ws2.mp3", f"/7/6/{i}/000.wav")
    sys.exit(0)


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
    message("לא הצלחתי לשמוע מה ביקשת. לחזרה הקישו כוכבית, ונסו שוב קרוב לטלפון.")
    sys.exit(0)


def norm(s):
    return re.sub(r"[^\w]", "", (s or "").lower())


# ---------- 2א. פודקאסט ----------
def curl_fetch(url):
    def f(raw):
        r = subprocess.run(["curl", "-sSL", "-A", UA, "-m", "1200", "-o", raw, url], capture_output=True, text=True)
        return r.returncode == 0 and os.path.exists(raw) and os.path.getsize(raw) > 20000
    return f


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
        message(f"מצאתי את הפודקאסט {clean(name)}, אבל אין בו פרקים. לחזרה הקישו כוכבית.")
        return True
    present(f"מצאתי את הפודקאסט {clean(name)}. הפרקים האחרונים:",
            [(t or f"פרק {i}", curl_fetch(u)) for i, (_, t, u) in enumerate(eps, 1)])
    return True


# ---------- 2ב. יוטיוב ----------
def yt_fetch(vid):
    def f(raw):
        for cookies, client in [(True, None), (True, "web_safari"), (True, "mweb"), (True, "tv"), (False, None), (False, "tv")]:
            extra = ["--extractor-args", f"youtube:player_client={client}"] if client else []
            if cookies:
                extra += ["--cookies", "/tmp/cookies.txt"]
            if os.path.exists(raw):
                os.remove(raw)
            r = subprocess.run(["yt-dlp"] + extra + ["-f", "bestaudio/best", "-o", raw, "--no-part", "--no-warnings",
                                f"https://www.youtube.com/watch?v={vid}"], capture_output=True, text=True)
            if r.returncode == 0 and os.path.exists(raw):
                return True
            print(f"::warning title=PSEARCH yt {client or 'default'} cookies={cookies}::{(r.stderr or '')[-200:]}", flush=True)
        return False
    return f


def youtube(qq):
    r = subprocess.run(["yt-dlp", "--cookies", "/tmp/cookies.txt", "--flat-playlist", "--no-warnings",
                        "--print", "%(id)s\t%(duration)s\t%(live_status)s\t%(title)s", f"ytsearch15:{qq}"],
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
        message(f"לא מצאתי ביוטיוב תוצאות עבור {q}. לחזרה הקישו כוכבית.")
        return
    present(f"חיפשת: {q}. התוצאות:", [(t, yt_fetch(v)) for v, t in hits], parallel=False)


if MODE == "pod":
    if not podcast():
        note("PSEARCH", "podcast not found - trying YouTube")
        youtube(q + " פודקאסט")
else:
    youtube(q)

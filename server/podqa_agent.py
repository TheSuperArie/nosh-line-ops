"""שאלות תוך כדי פרק פודקאסט (שלוחה 3) - 14/12/2026.
באמצע פרק מקישים 0 -> מקליטים שאלה בקול -> הסוכן שולח ל-Gemini את ההקלטה + תמלול הפרק -> התשובה מוקראת (אברי)
-> ממשיכים בפרק מאותו מקום (last_play של שלוחת הפרק).

מבנה לכל פרק /3/N/M (נוצר ומתוחזק כאן אוטומטית, כולל פרקים חדשים):
  בפרק עצמו: control_play0=go_to_folder -> B/1   (B = /3/9/NM, תיקייה נסתרת)
  0 בפרק -> B/6 "כן, מה לא ברור לך?" -> B/1 הקלטה (סולמית לסיום) -> B/5 "אני בודק את זה..." -> B/3 צלילים -> B/2 תשובה
  B/2 בסוף -> B/7 "יש לך עוד שאלה...?" -> B/8 הקלטה -> B/3 -> B/2 (תשובת המשך, עם זיכרון השיחה של אותו מתקשר)
  כשהמאזין אומר שהכל בסדר (או מקיש סולמית מיד) -> "מצוין, ממשיכים בפרק" -> B/4 = חזרה למקום שבו עצרו (last_play_of=3/N/M).
תמלול כל פרק נשמר פעם אחת ב-ivr2:/AgentCode/podtx_N_M.txt. המפתח של Gemini: ivr2:/AgentCode/gemini.txt (מסוד GEMINI_API_KEY).
בשבת לא רץ (מנהל הסוכנים עוצר). לא נכתבים ללוג מספרי טלפון או תוכן השאלות."""
import asyncio, base64, threading, json, os, re, subprocess, sys, tempfile, time, urllib.parse, urllib.request, uuid
from datetime import datetime
try:
    from zoneinfo import ZoneInfo
except ImportError:  # פייתון 3.8
    from backports.zoneinfo import ZoneInfo

API = "https://www.call2all.co.il/ym/api/"
KEY = os.environ.get("YM_TOKEN", "").strip().strip("'\"").strip()
IL = ZoneInfo("Asia/Jerusalem")
VOICE = os.environ.get("NEWS_VOICE") or "he-IL-AvriNeural"
MODELS = [os.environ.get("PODQA_MODEL") or "gemini-3.5-flash-lite", "gemini-3.6-flash", "gemini-3.5-flash"]  # (14/12) גיבוי כשמודל עמוס
MODEL = MODELS[0]  # (14/12) 2.5-flash כבר לא זמין למפתחות חדשים
# (16/12) שאלות המאזינים: מודל חזק יותר קודם - flash-lite לא הבין טוב הקלטות טלפון
QMODELS = [os.environ.get("PODQA_QMODEL") or "gemini-3.6-flash", "gemini-3.5-flash", "gemini-3.5-flash-lite"]
SERIES = ["1", "2", "3"]   # 3/1 שונות, 3/2 בינה מלאכותית, 3/3 כושר

EVERY = 5                  # שניות בין בדיקות הקלטה
HERE = os.path.dirname(os.path.abspath(__file__))
KEYS = ("control_play1=seconds_minus\ncontrol_play3=seconds_plus\ncontrol_play7=minut_minus\ncontrol_play9=minut_plus\n"
        "control_play5=wait\ncontrol_play0=root\ncontrol_play2=noop\ncontrol_play4=noop\ncontrol_play6=noop\ncontrol_play8=noop\nplay_beep=no")
# (14/12 16:08) הודעות השיחה
ASK = "כן, מה לא ברור לך?"                     # מקש 0 בפרק -> B/6 -> הקלטה B/1
GOT_IT = "אני בודק את זה, זה ייקח לי עד דקה."  # אחרי הקלטת שאלה -> B/5 -> צלילים B/3 -> תשובה B/2
MORE = "יש לך עוד שאלה, או שמה שאמרתי לא היה ברור מספיק? אם הכל בסדר, תגיד הכל בסדר, ונמשיך בפרק."  # אחרי תשובה -> B/7 -> הקלטה B/8
DONE = "מצוין, ממשיכים בפרק."
HIST_MIN = 20  # דקות שבהן שאלות המשך של אותו מתקשר על אותו פרק זוכרות את השיחה
SYSTEM = """אתה עונה בטלפון לשאלות של מאזינים לפרק פודקאסט בקו של קהילה חרדית. מצורפים תמלול הפרק והקלטת השאלה של המאזין.
ההקלטה היא משיחת טלפון (איכות נמוכה, לפעמים רעש), בעברית, לעיתים בהגייה אשכנזית/ישיבתית ועם מילים ביידיש או בארמית.
קודם הקשב היטב ורשום מילה במילה מה נאמר, והיעזר בתמלול הפרק כדי לפענח מילים לא ברורות (מונחים ושמות מהפרק).
החזר JSON בלבד: {"heard": "מה שנאמר בהקלטה, מילה במילה", "done": false, "question": "השאלה כפי שהבנת אותה, משפט קצר", "answer": "התשובה"}.
אם זו תגובה אחרי תשובה קודמת והמאזין אומר שהכל ברור / הכל בסדר / אין לו עוד שאלות / תודה (או שההקלטה שקטה ואין בה בקשה) - החזר {"heard": "...", "done": true, "question": "", "answer": ""}.
אם יש שיחה קודמת - זו שאלת המשך: התייחס למה שכבר נאמר, ואם המאזין אומר שלא הבין - הסבר שוב בדרך פשוטה יותר ועם דוגמה.
כללים לתשובה: עברית פשוטה ומדוברת, שתוקרא בקול - בלי רשימות, כוכביות, סימני עיצוב או קישורים. עד 5 משפטים קצרים.
לענות לפי מה שנאמר בפרק, ואם צריך - ידע כללי פשוט על אותו נושא. אם השאלה לא ברורה או לא נשמעה - לבקש בנימוס לשאול שוב.
לשאלה שאינה קשורה לנושא הפרק - לומר בנימוס שאפשר לשאול כאן רק על הפרק.
שפה נקייה ומכובדת. בענייני בריאות - מידע כללי בלבד, ולהמליץ להתייעץ עם רופא כשיש בעיה אישית.
לא לעסוק בנושאים שאינם מתאימים לקהל חרדי (תרבות פופולרית, ספורט, דתות אחרות, צניעות ועוד) - במקרה כזה להחזיר את השיחה לנושא הפרק."""


_status = []


def log(*a):
    line = datetime.now(IL).strftime("%d/%m %H:%M:%S") + " " + " ".join(str(x) for x in a)
    print(line.replace(" ", " [podqa] ", 1), flush=True)
    _status.append(re.sub(r"[^\w\s:./,-]", " ", line)[:150])  # תווים "מסוכנים" חתכו את קובץ הסטטוס ב-ימות  # גם לקובץ סטטוס ב-ימות (בלי מספרי טלפון ובלי תוכן שאלות)
    del _status[:-40]
    try:
        ym("UploadTextFile", what="ivr2:/AgentCode/podqa_status.txt", contents="\n".join(_status))
    except Exception:  # noqa: BLE001
        pass


def ym(name, **p):
    p["token"] = KEY
    req = urllib.request.Request(API + name, data=urllib.parse.urlencode(p).encode())
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


def text(path):
    try:
        return ym("GetTextFile", what=path).get("contents") or ""
    except Exception:  # noqa: BLE001
        return ""


def download(path):
    q = urllib.parse.urlencode({"token": KEY, "path": path})
    with urllib.request.urlopen(API + "DownloadFile?" + q, timeout=180) as r:
        d = r.read()
    if d[:1] == b"{" and b"responseStatus" in d[:200]:
        raise RuntimeError(d[:150].decode("utf-8", "replace"))
    return d


def upload_audio(path, data, name="a.mp3", convert=True):
    b = "----nosh" + uuid.uuid4().hex
    parts = [f'--{b}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode()
             for k, v in (("token", KEY), ("path", path)) + ((("convertAudio", "1"),) if convert else ())]
    parts.append(f'--{b}\r\nContent-Disposition: form-data; name="file"; filename="{name}"\r\nContent-Type: {"audio/wav" if name.endswith(".wav") and not convert else "application/octet-stream"}\r\n\r\n'.encode()
                 + data + b"\r\n")
    parts.append(f"--{b}--\r\n".encode())
    req = urllib.request.Request(API + "UploadFile", data=b"".join(parts), headers={"Content-Type": f"multipart/form-data; boundary={b}"})
    with urllib.request.urlopen(req, timeout=180) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


def listing(path):
    d = ym("GetIVR2Dir", path="ivr2:" + path)
    if d.get("responseStatus") != "OK":
        return None, [], []
    return d, [x.get("name") for x in d.get("dirs") or []], [x.get("name") for x in (d.get("files") or []) + (d.get("ini") or [])]


# ---------- הקראה ----------
_tts = None


def render(t):
    global _tts
    if _tts is None:
        try:
            import edge_tts
        except ImportError:
            subprocess.run([sys.executable, "-m", "pip", "install", "-q", "edge-tts"], capture_output=True, timeout=600)
            import importlib, site
            importlib.invalidate_caches()
            for d in site.getsitepackages() + [site.getusersitepackages()]:
                if d not in sys.path:
                    sys.path.append(d)
            import edge_tts
        _tts = edge_tts
    p = os.path.join(tempfile.gettempdir(), f"podqa_{uuid.uuid4().hex}.mp3")
    try:
        asyncio.run(asyncio.wait_for(_tts.Communicate(t, VOICE, rate="+0%").save(p), 90))
        data = open(p, "rb").read()
        return data if len(data) > 1000 else None
    finally:
        try:
            os.remove(p)
        except OSError:
            pass


def ffmpeg():
    """ffmpeg סטטי בתיקיית הסוכנים (אותו אחד של סוכן הרדיו/המבזקים; מוריד אם חסר)."""
    import io, platform, stat, tarfile
    ff = os.path.join(HERE, "bin", "ffmpeg")
    if not os.path.exists(ff):
        os.makedirs(os.path.dirname(ff), exist_ok=True)
        arm = "aarch64" in platform.machine() or "arm" in platform.machine()
        t = subprocess.run(["curl", "-sSL", "-m", "600", "https://johnvansickle.com/ffmpeg/releases/ffmpeg-release-"
                            + ("arm64" if arm else "amd64") + "-static.tar.xz"], capture_output=True).stdout
        with tarfile.open(fileobj=io.BytesIO(t), mode="r:xz") as tf:
            mb = next(x for x in tf.getmembers() if x.name.endswith("/ffmpeg"))
            open(ff, "wb").write(tf.extractfile(mb).read())
        os.chmod(ff, os.stat(ff).st_mode | stat.S_IEXEC)
    return ff


def to_mp3(data, kbps="16k", clean=False):
    src = os.path.join(tempfile.gettempdir(), f"podqa_{uuid.uuid4().hex}.wav")
    dst = src[:-4] + ".mp3"
    open(src, "wb").write(data)
    # (16/12) הקלטת טלפון: חיתוך רעש נמוך/גבוה ועוצמה אחידה - לתמלול טוב יותר
    af = (["-af", "highpass=f=120,lowpass=f=3700,dynaudnorm=f=150:g=15"]
          if clean else [])
    try:
        subprocess.run([ffmpeg(), "-y", "-loglevel", "error", "-i", src, *af, "-ac", "1", "-ar", "16000", "-b:a", kbps, dst],
                       check=True, timeout=600, capture_output=True)
        return open(dst, "rb").read()
    finally:
        for f in (src, dst):
            try:
                os.remove(f)
            except OSError:
                pass


# ---------- Gemini ----------
def gemini_key():
    try:
        d = download("ivr2:/AgentCode/gemini.txt")
    except Exception:  # noqa: BLE001
        return ""
    if d.startswith(b"B64:"):
        d = base64.b64decode(d[4:])
    return d.decode().strip()


def gemini(parts, key, json_out=False, max_tokens=8192, models=None, timeout=240):
    """מנסה כל מודל ברשימה (עומס / תקלה זמנית -> המודל הבא)."""
    err = None
    for i, model in enumerate(models or MODELS):
        try:
            return _gemini(parts, key, json_out, max_tokens, model, timeout)
        except Exception as e:  # noqa: BLE001
            err = e
            log("gemini", model, "failed:", str(e)[:90])
            time.sleep(1 + i)
    raise err


_no_think = set()  # מודלים שלא מקבלים thinkingConfig


def _gemini(parts, key, json_out, max_tokens, model, timeout=240):
    # (16/12) חשיבה נמוכה: מהר יותר, וטוקני החשיבה לא "אוכלים" את התמלול (תמלולים נחתכו באמצע)
    cfg = {"temperature": 0.3, "maxOutputTokens": max_tokens, **({"responseMimeType": "application/json"} if json_out else {})}
    if model not in _no_think:
        cfg["thinkingConfig"] = {"thinkingLevel": "low"}
    body = {"contents": [{"role": "user", "parts": parts}], "generationConfig": cfg}
    f = os.path.join(tempfile.gettempdir(), f"podqa_{uuid.uuid4().hex}.json")
    json.dump(body, open(f, "w"))
    try:  # curl - בשרת הזה ה-ssl של פייתון לא תמיד עובד
        out = subprocess.run(["curl", "-sS", "-m", str(timeout), "-H", "Content-Type: application/json", "--data-binary", "@" + f,
                              f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={key}"],
                             capture_output=True, text=True).stdout
    finally:
        os.remove(f)
    r = json.loads(out or "{}")
    if "error" in r:
        msg = str(r["error"].get("message"))
        if "thinking" in msg.lower() and model not in _no_think:
            _no_think.add(model)
            return _gemini(parts, key, json_out, max_tokens, model, timeout)
        raise RuntimeError("gemini: " + msg[:150])
    if not r.get("candidates"):
        raise RuntimeError("gemini: no answer (timeout?)")
    c = r["candidates"][0]
    t = "".join(p.get("text", "") for p in (c.get("content") or {}).get("parts") or [] if not p.get("thought"))
    if c.get("finishReason") == "MAX_TOKENS":
        log("gemini", model, "hit max tokens", len(t))
    return t


def transcript(n, m, key, quick=False):
    """quick=True (בזמן שאלה): תמלול שמור קיים מספיק גם אם קצר - התמלול המלא נעשה ברקע."""
    path = f"ivr2:/AgentCode/podtx_{n}_{m}.txt"
    t = text(path)
    if len(t) > 3000 or quick and len(t) > 200:  # (16/12) תמלולים קצרים מזה נחתכו באמצע (טוקני חשיבה) - מתמללים מחדש
        return t
    d, _, files = listing(f"/3/{n}/{m}")
    wav = next((f for f in sorted(files) if re.match(r"^\d{3}\.wav$", f)), None)
    if not wav:
        return ""
    log("transcribing", n, m)
    audio = to_mp3(download(f"ivr2:/3/{n}/{m}/{wav}"))
    t = gemini([{"inline_data": {"mime_type": "audio/mp3", "data": base64.b64encode(audio).decode()}},
                {"text": "תמלל את הפרק הזה בעברית, מילה במילה ככל האפשר, בלי הערות."}], key, max_tokens=32000)
    if len(t) > 3000:
        ym("UploadTextFile", what=path, contents=t)
        log("transcript saved", n, m, len(t))
    return t


# ---------- מבנה השלוחות ----------
def base(n, m):
    return f"/3/9/{n}{m}"


_assets = {}


def silence():
    """קובץ WAV שקט (0.3 שנ', 8kHz) - דורס את הודעת המערכת M1005 "סוף הודעות" בתיקיות השאלה (16/12).
    עולה בלי convertAudio (עם המרה ימות לא שמר אותו)."""
    import io, wave
    buf = io.BytesIO()
    w = wave.open(buf, "wb")
    w.setnchannels(1); w.setsampwidth(2); w.setframerate(8000); w.writeframes(b"\0\0" * 2400)
    w.close()
    return buf.getvalue()


def asset(name):
    if name not in _assets:
        _assets[name] = (download("ivr2:/7/4/000.wav") if name == "blips" else silence() if name == "silence" else render(
            {"got": GOT_IT, "ask": ASK, "more": MORE}[name]))
    return _assets[name]


def provision(n, m):
    """יוצר את שלוחות השאלה של פרק ומפעיל את מקש 8 בפרק."""
    b = base(n, m)
    exts = [(b + "/6", "playfile", f"type=playfile\ntitle=מה לא ברור\nstart=min\nplayfile_end_goto={b}/1\nplayfile_error_goto={b}/1\nplay_beep=no"),
            (b + "/7", "playfile", f"type=playfile\ntitle=עוד שאלה\nstart=min\nplayfile_end_goto={b}/8\nplayfile_error_goto={b}/8\nplay_beep=no"),
            (b + "/8", "record", f"type=record\ntitle=שאלת המשך על פרק {n}/{m}\nfolder_move=this_folder\nrecord_title=no\nsay_record_number=no\n"
                                  f"set_record_name=no\nsay_record_menu=no\nemeil_send=cancel\nrecord_ok=#\noption_record=3-1-20\nrecord_end_goto={b}/3"),
            (b + "/1", "record", f"type=record\ntitle=שאלה על פרק {n}/{m}\nfolder_move=this_folder\nrecord_title=no\nsay_record_number=no\n"
                                  f"set_record_name=no\nsay_record_menu=no\nemeil_send=cancel\nrecord_ok=#\noption_record=3-1-20\nrecord_end_goto={b}/5"),
            (b + "/5", "playfile", f"type=playfile\ntitle=השאלה התקבלה\nstart=min\nplayfile_end_goto={b}/3\nplayfile_error_goto={b}/3\nplay_beep=no"),
            (b + "/3", "playfile", f"type=playfile\ntitle=המתנה לתשובה\nstart=min\nplayfile_end_goto={b}/2\nplayfile_error_goto={b}/2\nplay_beep=no"),
            (b + "/2", "playfile", f"type=playfile\ntitle=תשובה\nstart=min\nplayfile_end_goto={b}/7\nplayfile_error_goto={b}/3\n{KEYS}"),
            (b + "/4", "last_play", f"type=last_play\ntitle=חזרה לפרק {n}/{m}\nlast_play_of=3/{n}/{m}")]
    if "/3/9" not in _made:
        if "9" not in (listing("/3")[1] or []):
            ym("UpdateExtension", path="ivr2:/3/9", type="menu")
        ym("UploadTextFile", what="ivr2:/3/9/ext.ini", contents="type=menu\ntitle=שאלות על פרקים (נסתר)")
        _made.add("/3/9")
    _, have, _ = listing("/3/9")
    if f"{n}{m}" not in (have or []):
        ym("UpdateExtension", path=f"ivr2:{b}", type="menu")
    ym("UploadTextFile", what=f"ivr2:{b}/ext.ini", contents=f"type=menu\ntitle=שאלות על פרק {n}/{m}")
    _, sub, _ = listing(b)
    for path, typ, ini in exts:
        if path.rsplit("/", 1)[1] not in (sub or []):
            ym("UpdateExtension", path=f"ivr2:{path}", type=typ)
        ym("UploadTextFile", what=f"ivr2:{path}/ext.ini", contents=ini)
    upload_audio(f"ivr2:{b}/3/000.wav", asset("blips"), "b.wav")
    for sub_, name in (("5", "got"), ("6", "ask"), ("7", "more")):
        a = asset(name)
        if a:
            upload_audio(f"ivr2:{b}/{sub_}/000.wav", a)
    # (16/12) בלי "סוף הודעות" אחרי כל הודעה בשיחת השאלה (5 בודק, 3 צלילים, 2 תשובה, 6, 7)
    try:
        sil = asset("silence")
        for sub_ in ("2", "3", "5", "6", "7"):
            r = upload_audio(f"ivr2:{b}/{sub_}/M1005.wav", sil, "s.wav", convert=False)
            if r.get("responseStatus") != "OK" or sub_ == "2" and b.endswith("/11"):
                log("silence upload", b, sub_, re.sub(r"[^\w:./ -]", " ", str(r))[:120])
    except Exception as e:  # noqa: BLE001
        log("silence error", str(e)[:120])
    # (15:46) בפרק: מקש 0 -> הקלטת שאלה, סולמית -> תפריט הסדרה, 8 לא פעיל
    ini = text(f"ivr2:/3/{n}/{m}/ext.ini")
    if ini:
        drop = ("control_play8=", "playfile_control_play_8_goto=", "control_play0=", "playfile_control_play_0_goto=", "control_play#=")
        lines = [ln for ln in ini.splitlines() if not ln.startswith(drop)]
        go = "9" if text(f"ivr2:{b}/9/ext.ini").startswith("type=api") else "6"  # (29/12) פרק שעבר לשיחה בשלוחת API (podapi_agent)
        lines += ["control_play8=noop", "control_play0=go_to_folder", f"playfile_control_play_0_goto={b}/{go}", "control_play#=return"]
        ym("UploadTextFile", what=f"ivr2:/3/{n}/{m}/ext.ini", contents="\n".join(lines))
    log("provisioned", b)


_made = set()


def episodes():
    out = []
    for n in SERIES:
        _, dirs, _ = listing(f"/3/{n}")
        for m in sorted(d for d in (dirs or []) if d.isdigit()):
            if "type=playfile" in text(f"ivr2:/3/{n}/{m}/ext.ini"):  # לא שלוחות חזרה (last_play) ישנות
                out.append((n, m))
    return out


def norm_phone(p):
    p = re.sub(r"\D", "", p or "")
    return "0" + p[3:] if p.startswith("972") else p


def caller_of(folder, filenum):
    """מי הקליט: השורה האחרונה ביומן ההקלטות של התיקייה עם אותו מספר קובץ (לא נכתב ללוג)."""
    who = ""
    for line in text(f"ivr2:{folder}/record_log.ymgr").splitlines():
        f = dict(x.split("#", 1) for x in line.strip().split("%") if "#" in x)
        if f.get("FileNumber") == filenum:
            who = norm_phone(f.get("Phone"))
    return who


history = {}  # (n, m, phone) -> {"t": זמן, "qa": [(שאלה, תשובה)]}


def answer(n, m, sub, rec, key):
    """sub = "1" שאלה ראשונה (אחרי מקש 0), "8" תגובה/שאלת המשך אחרי תשובה."""
    b = base(n, m)
    _, _, old = listing(b + "/2")
    for f in old:
        if f.endswith(".wav"):
            ym("FileAction", action="delete", what=f"ivr2:{b}/2/{f}")
    who = caller_of(f"{b}/{sub}", rec[:3]) or "?"
    h = history.get((n, m, who))
    if not h or time.time() - h["t"] > HIST_MIN * 60:
        h = history[(n, m, who)] = {"t": time.time(), "qa": []}
    done, say = False, ""
    if not key:
        done, say = True, "שירות השאלות עוד לא הופעל. ממשיכים בפרק."
    else:
        try:
            audio_q = download(f"ivr2:{b}/{sub}/{rec}")
            if sub == "8" and len(audio_q) < 8000:  # כמעט בלי הקלטה (הקישו סולמית מיד) = הכל בסדר
                done = True
            else:
                try:
                    q = to_mp3(audio_q, "32k", clean=True)
                except Exception:  # noqa: BLE001
                    q = to_mp3(audio_q, "32k")
                tx = transcript(n, m, key, quick=True)
                prev = "".join(f"\nשאלה: {x}\nתשובה: {y}" for x, y in h["qa"][-4:])
                raw = gemini([{"text": SYSTEM + "\n\nתמלול הפרק:\n" + (tx[:120000] or "(אין תמלול)")
                               + ("\n\nהשיחה עד עכשיו עם המאזין:" + prev if prev else "")},
                              {"inline_data": {"mime_type": "audio/mp3", "data": base64.b64encode(q).decode()}},
                              {"text": ("זו תגובת המאזין אחרי התשובה האחרונה." if sub == "8" else "זו השאלה של המאזין.")
                               + " החזר JSON כמו שנאמר."}], key, json_out=True, max_tokens=1500, models=QMODELS, timeout=70)
                j = json.loads(re.sub(r"^```(json)?|```$", "", raw.strip()))
                done = bool(j.get("done")) and sub == "8"
                qa, ans = str(j.get("question") or "").strip(), re.sub(r"[*#_`>]", "", str(j.get("answer") or "").strip())
                if not done:
                    if not ans:
                        ans = "לא שמעתי טוב את השאלה. אפשר לנסות לשאול שוב."
                    h["qa"].append((qa, ans))
                    say = (f"שאלת: {qa}. " if qa and sub == "1" else "") + ans
        except Exception as e:  # noqa: BLE001
            log("answer error", str(e)[:200])
            done, say = True, "סליחה, לא הצלחתי למצוא תשובה כרגע. אפשר לנסות שוב מאוחר יותר. ממשיכים בפרק."
    h["t"] = time.time()
    # אחרי תשובה -> "יש לך עוד שאלה?" (B/7); כשהכל בסדר -> חזרה לפרק (B/4)
    ym("UploadTextFile", what=f"ivr2:{b}/2/ext.ini",
       contents=f"type=playfile\ntitle=תשובה\nstart=min\nplayfile_end_goto={b}/{'4' if done else '7'}\nplayfile_error_goto={b}/3\n{KEYS}")
    audio = render(say or DONE)
    if audio:
        upload_audio(f"ivr2:{b}/2/000.wav", audio)
    log("answered", b, "followup" if sub == "8" else "question", "done" if done else f"{len(say)} chars")


def main():
    key = gemini_key()
    log("started", "gemini key", "yes" if key else "NO")
    known, last_scan, _pre = set(), 0, []
    while True:
        try:
            if time.time() - last_scan > 600:  # פרקים חדשים -> מקש 8 ושלוחות שאלה
                eps = episodes()
                for n, m in eps:
                    if (n, m) not in known:
                        provision(n, m)
                        known.add((n, m))
                key = gemini_key() or key
                last_scan = time.time()
                if key and not (_pre and _pre[0].is_alive()):  # תמלול מראש ברקע - לא מעכב תשובות לשאלות
                    def pre(eps_, k_):
                        for n_, m_ in eps_:
                            try:
                                transcript(n_, m_, k_)
                            except Exception as e:  # noqa: BLE001
                                log("pre-transcript error", n_, m_, str(e)[:160])
                    _pre[:] = [threading.Thread(target=pre, args=(sorted(known), key), daemon=True)]
                    _pre[0].start()
            for n, m in sorted(known):
                for sub in ("1", "8"):  # 8 = תגובה אחרי תשובה (תמיד בודקים - שמאזין לא ייתקע בהמתנה)
                    _, _, files = listing(base(n, m) + "/" + sub)
                    for rec in [f for f in files if re.match(r"^\d{3}\.wav$", f)]:
                        answer(n, m, sub, rec, key)
                        ym("FileAction", action="delete", what=f"ivr2:{base(n, m)}/{sub}/{rec}")
        except Exception as e:  # noqa: BLE001
            log("error", str(e)[:200])
        time.sleep(EVERY)


if __name__ == "__main__":  # (29/12) podapi_agent משתמש בפונקציות של הקובץ הזה
    main()

"""(14/12) העלאת פרק פודקאסט לשלוחה 3 - הקריין (אברי) אומר את כותרת הפרק ואת אורכו, הפסקה קצרה, ואז הפרק.

שני מצבים:
- FOLDER=/3/N       : הפרק נכנס לשלוחה עצמה (playfile), המספר הגבוה ביותר = נשמע ראשון.
- FOLDER=/3/N/M     : (ביקש 14/12) כל פרק בשלוחת משנה משלו. השלוחה /3/N נהיית תפריט, ותפריט ההקראה שלה
                      נבנה מחדש אוטומטית עם כותרות כל הפרקים ("לפרק 1, מבוא לכושר, הקישו 1...").
                      הכותרות נשמרות ב-ivr2:/AgentCode/pod_3_N.json.

env: SRC = קישור לקובץ שמע או שם קובץ בענף podin של המאגר; TITLE = הכותרת שהקריין אומר לפני הפרק;
     MTITLE = כותרת קצרה לתפריט (ברירת מחדל: TITLE בלי "פרק N:"); PNAME = שם הסדרה לתפריט (למשל "פודקאסט כושר");
     KEEP = כמה פרקים לשמור (מצב ראשון בלבד, 0 = הכל); MENU_ONLY=1 = רק לבנות מחדש את תפריט /3/N."""
import json, os, re, subprocess, sys, urllib.parse, urllib.request

API = "https://www.call2all.co.il/ym/api/"
KEY = os.environ.get("YM_TOKEN", "").strip()
SRC = (os.environ.get("SRC") or "").strip()
FOLDER = (os.environ.get("FOLDER") or "").strip().rstrip("/")
TITLE = re.sub(r"\s+", " ", os.environ.get("TITLE") or "").strip()
MTITLE = re.sub(r"\s+", " ", os.environ.get("MTITLE") or "").strip()
PNAME = (os.environ.get("PNAME") or "").strip()
KEEP = int(os.environ.get("KEEP") or 0)
MENU_ONLY = (os.environ.get("MENU_ONLY") or "") == "1"
VOICE = os.environ.get("NEWS_VOICE") or "he-IL-AvriNeural"
KEYS = ("control_play1=seconds_minus\ncontrol_play3=seconds_plus\ncontrol_play7=minut_minus\ncontrol_play9=minut_plus\n"
        "control_play5=wait\ncontrol_play4=next\ncontrol_play0=root\ncontrol_play2=noop\ncontrol_play8=noop\ncontrol_play6=plus\n"
        "play_beep=no\nlog_playback_play_stop=yes\nlog_playback_play_stop_month_save_root_log=yes\n"
        "save_last_play=yes\nlast_play_tfr=yes")  # (14/12) מיקום אחרון נשמר לכל פרק בנפרד + הצעה לחזור אליו בכניסה
RESUME = "5"  # (14/12) מקש 5 בכל סדרה = חזרה למקום האחרון שהאזנתם בסדרה הזו (בנפרד משלוחה 5 של הקו). פרק 5 ומעלה = מקש אחד יותר


def ep_no(k):  # מספר הפרק לפי מספר השלוחה (שלוחה 5 שמורה לחזרה)
    return int(k) - 1 if int(k) > int(RESUME) else int(k)


def ym(name, **p):
    p["token"] = KEY
    req = urllib.request.Request(API + name, data=urllib.parse.urlencode(p).encode())
    with urllib.request.urlopen(req, timeout=120) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


def upload(path, local):
    out = subprocess.run(["curl", "-sS", "-m", "1800", "-F", f"token={KEY}", "-F", f"path=ivr2:{path}", "-F", "convertAudio=1",
                          "-F", f"file=@{local};filename=a.mp3", API + "UploadFile"], capture_output=True, text=True).stdout
    if '"OK"' not in out:
        sys.exit(f"העלאה נכשלה {path}: {out[:200]}")
    return out


def tts(text, out):
    subprocess.run(["edge-tts", "--voice", VOICE, "--rate=+0%", "--text", text, "--write-media", out], check=True, timeout=180)
    if os.path.getsize(out) < 2000:
        sys.exit("ההקראה נכשלה (קובץ ריק)")


def listing(path):
    d = ym("GetIVR2Dir", path="ivr2:" + path)
    if d.get("responseStatus") != "OK":
        sys.exit(f"אין גישה לתיקייה {path}: {d}")
    return [x.get("name") for x in d.get("dirs") or []], d


m = re.fullmatch(r"(/3/\d)(?:/(\d))?", FOLDER)
if not m:
    sys.exit(f"FOLDER לא תקין ({FOLDER!r}) - רק /3/N או /3/N/M")
parent, ep = m.group(1), m.group(2)
if ep == RESUME:
    sys.exit(f"שלוחה {FOLDER} שמורה לחזרה למקום האחרון - פרק 5 עולה לשלוחה 6, פרק 6 ל-7 וכו'")
idx_path = "ivr2:/AgentCode/pod" + parent.replace("/", "_") + ".json"

if not MENU_ONLY:
    if not SRC:
        sys.exit("חסר SRC")
    url = SRC if SRC.startswith("http") else "https://raw.githubusercontent.com/TheSuperArie/nosh-line-ops/podin/" + urllib.parse.quote(SRC)
    subprocess.run(["curl", "-fsSL", "-m", "900", "-o", "/tmp/raw", url], check=True)
    try:
        dur = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", "/tmp/raw"],
                                   capture_output=True, text=True).stdout.strip() or 0)
    except ValueError:
        dur = 0
    if dur < 5:
        sys.exit("הקובץ שהורד אינו שמע תקין")
    BR = "16k" if dur > 3 * 3600 else "24k"
    if TITLE:
        mins = max(1, round(dur / 60))  # (14/12) גם אורך הפרק לפני הפרק
        tts(TITLE.rstrip(".") + ". אורך הפרק: " + ("דקה אחת" if mins == 1 else f"{mins} דקות") + ".", "/tmp/intro.mp3")
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", "/tmp/intro.mp3", "-f", "lavfi", "-t", "0.8", "-i", "anullsrc=r=16000:cl=mono",
                        "-i", "/tmp/raw", "-filter_complex",
                        "[0:a]aresample=16000,aformat=channel_layouts=mono[a];[1:a]aformat=channel_layouts=mono[b];"
                        "[2:a]aresample=16000,aformat=channel_layouts=mono[c];[a][b][c]concat=n=3:v=0:a=1[o]",
                        "-map", "[o]", "-ac", "1", "-ar", "16000", "-b:a", BR, "/tmp/p.mp3"], check=True)
    else:
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", "/tmp/raw", "-vn", "-ac", "1", "-ar", "16000", "-b:a", BR, "/tmp/p.mp3"], check=True)

    if ep:  # שלוחת משנה לפרק: יוצרים רק אם אינה קיימת (UpdateExtension על תיקייה קיימת עלול לפגוע בה)
        dirs, _ = listing(parent)
        if ep not in dirs:
            print("mkext", FOLDER, ym("UpdateExtension", path=f"ivr2:{FOLDER}", type="playfile").get("responseStatus"))
        qa = f"/3/9/{parent[-1]}{ep}/1"  # (14/12) מקש 8 = שאלה על הפרק (server/podqa_agent.py בונה את שלוחות השאלה)
        ini = f"type=playfile\ntitle={(MTITLE or TITLE)[:60]}\n{KEYS}".replace("control_play8=noop", f"control_play8=go_to_folder\nplayfile_control_play_8_goto={qa}")
        ym("UploadTextFile", what=f"ivr2:{FOLDER}/ext.ini", contents=ini)
    _, d = listing(FOLDER)
    nums = sorted(int(x.group(1)) for f in d.get("files") or [] if (x := re.match(r"^(\d{3})\.wav$", f.get("name", ""))))
    if ep:  # בשלוחת פרק יש קובץ אחד - העלאה חוזרת מחליפה אותו
        for n in nums:
            ym("FileAction", action="delete", what=f"ivr2:{FOLDER}/{n:03d}.wav")
        nums = []
    elif KEEP:
        for n in nums[:max(0, len(nums) - (KEEP - 1))]:
            ym("FileAction", action="delete", what=f"ivr2:{FOLDER}/{n:03d}.wav")
    slot = f"{(nums[-1] + 1) if nums else 100:03d}"
    out = upload(f"{FOLDER}/{slot}.wav", "/tmp/p.mp3")
    print(f"::notice title=PODUP::{FOLDER}/{slot} {dur / 60:.1f} min {os.path.getsize('/tmp/p.mp3') / 1048576:.1f}MB {out[:120]}")

if ep or MENU_ONLY:  # תפריט /3/N עם כותרות כל הפרקים
    try:
        idx = json.loads(ym("GetTextFile", what=idx_path).get("contents") or "{}")
    except ValueError:
        idx = {}
    if not isinstance(idx, dict):
        idx = {}
    if ep:
        idx[ep] = MTITLE or re.sub(r"^פרק\s*\d+\s*[:\-–]\s*", "", TITLE).rstrip(".?!") or f"פרק {ep}"
    if PNAME:
        idx["_name"] = PNAME
    ym("UploadTextFile", what=idx_path, contents=json.dumps(idx, ensure_ascii=False))
    ini = ym("GetTextFile", what=f"ivr2:{parent}/ext.ini").get("contents") or ""
    if "type=menu" not in ini:
        ym("UploadTextFile", what=f"ivr2:{parent}/ext.ini", contents=f"type=menu\ntitle={idx.get('_name') or 'פודקאסט'}")
    eps = sorted((k for k in idx if k.isdigit() and k != RESUME), key=int)
    # שלוחת חזרה למקום האחרון בסדרה (last_play שמחפש רק בשלוחות של הסדרה)
    dirs, _ = listing(parent)
    if RESUME not in dirs:
        print("mkext", parent + "/" + RESUME, ym("UpdateExtension", path=f"ivr2:{parent}/{RESUME}", type="last_play").get("responseStatus"))
    ym("UploadTextFile", what=f"ivr2:{parent}/{RESUME}/ext.ini",
       contents=f"type=last_play\ntitle=חזרה למקום האחרון - {idx.get('_name') or 'פודקאסט'}\nlast_play_of={parent.strip('/')}")
    text = ((idx.get("_name") or "פודקאסט") + ". " + " ".join(f"לפרק {ep_no(k)}, {idx[k]}, הקישו {k}." for k in eps)
            + f" לחזרה למקום שבו הפסקתם בסדרה הזו, הקישו {RESUME}. בזמן ההאזנה לפרק, הקישו 8 כדי לשאול שאלה על הפרק. לחזרה הקישו כוכבית.")
    tts(text, "/tmp/menu.mp3")
    upload(f"{parent}/M1000.wav", "/tmp/menu.mp3")
    print(f"::notice title=PODMENU::{parent} {text}")

"""(14/12) העלאה ידנית של פרק פודקאסט לשלוחה 3/N - הקריין (אברי) אומר את כותרת הפרק, הפסקה קצרה, ואז הפרק.
env: SRC = קישור לקובץ שמע (או נתיב בענף podin של המאגר), FOLDER = /3/1, TITLE = כותרת הפרק, KEEP = כמה פרקים לשמור (0 = הכל).
הפרק החדש מקבל את המספר הגבוה ביותר = נשמע ראשון (ברירת המחדל של playfile היא start=max)."""
import json, os, re, subprocess, sys, urllib.parse, urllib.request

API = "https://www.call2all.co.il/ym/api/"
KEY = os.environ.get("YM_TOKEN", "").strip()
SRC = (os.environ.get("SRC") or "").strip()
FOLDER = (os.environ.get("FOLDER") or "").strip().rstrip("/")
TITLE = (os.environ.get("TITLE") or "").strip()
KEEP = int(os.environ.get("KEEP") or 0)
VOICE = os.environ.get("NEWS_VOICE") or "he-IL-AvriNeural"


def ym(name, **p):
    p["token"] = KEY
    req = urllib.request.Request(API + name, data=urllib.parse.urlencode(p).encode())
    with urllib.request.urlopen(req, timeout=120) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


if not (SRC and re.fullmatch(r"/3/\d", FOLDER)):
    sys.exit(f"חסר SRC או FOLDER לא תקין ({FOLDER!r})")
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
    t = re.sub(r"\s+", " ", TITLE).strip().rstrip(".")
    m = max(1, round(dur / 60))  # (14/12) גם אורך הפרק לפני הפרק
    t += ". אורך הפרק: " + ("דקה אחת" if m == 1 else f"{m} דקות")
    subprocess.run(["edge-tts", "--voice", VOICE, "--rate=+0%", "--text", t.rstrip(".") + ".", "--write-media", "/tmp/intro.mp3"],
                   check=True, timeout=120)
    if os.path.getsize("/tmp/intro.mp3") < 2000:
        sys.exit("הקראת הכותרת נכשלה (קובץ ריק)")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", "/tmp/intro.mp3", "-f", "lavfi", "-t", "0.8", "-i", "anullsrc=r=16000:cl=mono",
                    "-i", "/tmp/raw", "-filter_complex",
                    "[0:a]aresample=16000,aformat=channel_layouts=mono[a];[1:a]aformat=channel_layouts=mono[b];"
                    "[2:a]aresample=16000,aformat=channel_layouts=mono[c];[a][b][c]concat=n=3:v=0:a=1[o]",
                    "-map", "[o]", "-ac", "1", "-ar", "16000", "-b:a", BR, "/tmp/p.mp3"], check=True)
else:
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", "/tmp/raw", "-vn", "-ac", "1", "-ar", "16000", "-b:a", BR, "/tmp/p.mp3"], check=True)
d = ym("GetIVR2Dir", path="ivr2:" + FOLDER)
if d.get("responseStatus") != "OK":
    sys.exit(f"אין גישה לתיקייה {FOLDER}: {d}")
nums = sorted(int(m.group(1)) for f in d.get("files") or [] if (m := re.match(r"^(\d{3})\.wav$", f.get("name", ""))))
if KEEP:
    for n in nums[:max(0, len(nums) - (KEEP - 1))]:
        ym("FileAction", action="delete", what=f"ivr2:{FOLDER}/{n:03d}.wav")
slot = f"{(nums[-1] + 1) if nums else 100:03d}"
out = subprocess.run(["curl", "-sS", "-m", "1800", "-F", f"token={KEY}", "-F", f"path=ivr2:{FOLDER}/{slot}.wav", "-F", "convertAudio=1",
                      "-F", "file=@/tmp/p.mp3;filename=p.mp3", API + "UploadFile"], capture_output=True, text=True).stdout
print(f"::notice title=PODUP::{FOLDER}/{slot} {dur / 60:.1f} min {os.path.getsize('/tmp/p.mp3') / 1048576:.1f}MB {out[:150]}")
if '"OK"' not in out:
    sys.exit(1)

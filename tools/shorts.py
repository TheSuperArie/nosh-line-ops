"""מוריד שורטים חדשים מערוץ יוטיוב לתיקייה out/ (קובץ לכל שורט), ומשם הם יוצאים כ-artifact ליום אחד.
קלט (env): CHANNEL = כתובת דף השורטים, N = כמה אחרונים לבדוק (רק כאלה שהכותרת שלהם בעברית - הערוץ מעלה גם באנגלית), HAVE = מזהים שכבר יש בדרייב (מופרדים בפסיק).
שם קובץ: YYYY-MM-DD - כותרת [videoid].mp4. המזהה בסוגריים הוא מה שמונע הורדה כפולה."""
import json, os, re, subprocess, sys

CH = os.environ.get("CHANNEL") or "https://www.youtube.com/@MercazDafYomi/shorts"
if not re.fullmatch(r"https://www\.youtube\.com/(@[\w.\-]+|channel/[\w\-]+)/shorts", CH):
    sys.exit("::error::bad channel url")
N = max(1, min(int(os.environ.get("N") or 30), 100))
HAVE = set(re.findall(r"[\w\-]{11}", os.environ.get("HAVE") or ""))
COOKIES = ["--cookies", "/tmp/cookies.txt"]
# קודם בלי עוגיות (פחות שוחק אותן), ואם יוטיוב חוסם - עם
ATTEMPTS = [[], COOKIES, COOKIES + ["--extractor-args", "youtube:player_client=tv"],
            COOKIES + ["--extractor-args", "youtube:player_client=mweb"]]
FMT = "bv*[vcodec^=avc1][ext=mp4]+ba[ext=m4a]/b[ext=mp4]/bv*+ba/b"

def yt(args, timeout):
    try:
        r = subprocess.run(["yt-dlp", "--no-warnings", *args], capture_output=True, text=True, timeout=timeout)
        return r.returncode, r.stdout, r.stderr
    except subprocess.TimeoutExpired:
        return 1, "", "timeout"

ids = []
for extra in ([], COOKIES):
    rc, out, err = yt(["--flat-playlist", "--playlist-end", str(N * 5), "--print", "%(id)s\t%(title)s", *extra, CH], 180)
    rows = [x.split("\t", 1) for x in out.splitlines() if re.match(r"[\w\-]{11}\t", x)]
    ids = [v for v, t in rows if re.search("[א-ת]", t)][:N]
    if rows:
        print(f"::notice title=SHORTS scan::{len(rows)} שורטים נסרקו, מתוכם {len(ids)} אחרונים בעברית")
        break
if not ids:
    sys.exit(f"::error title=SHORTS list::{err[-300:]}")
todo = [i for i in ids if i not in HAVE]
print(f"::notice title=SHORTS list::{len(ids)} נבדקו, {len(todo)} חדשים")
os.makedirs("out", exist_ok=True)
manifest, failed = [], []
for pos, vid in enumerate(todo):
    err = ""
    for extra in ATTEMPTS:
        rc, out, err = yt(["-f", FMT, "-S", "res:1080", "--merge-output-format", "mp4", "--no-simulate", "--no-playlist",
                           "--print", "after_move:%(.{id,title,upload_date,duration,width,height})j",
                           "-o", f"out/{vid}.%(ext)s", *extra, f"https://www.youtube.com/watch?v={vid}"], 420)
        if rc == 0 and os.path.exists(f"out/{vid}.mp4"):
            break
    else:
        failed.append(vid)
        print(f"::warning title=SHORTS {vid}::{err[-300:]}")
        continue
    info = json.loads(out.strip().splitlines()[-1])
    d = info.get("upload_date") or "00000000"
    title = re.sub(r"\s+", " ", re.sub(r'[\\/:*?"<>|\x00-\x1f]', " ", info.get("title") or vid)).strip()[:120]
    manifest.append({**info, "file": f"{vid}.mp4", "name": f"{d[:4]}-{d[4:6]}-{d[6:]} - {title} [{vid}].mp4",
                     "size": os.path.getsize(f"out/{vid}.mp4")})
    print(f"{pos + 1}/{len(todo)} {vid} {info.get('width')}x{info.get('height')} {manifest[-1]['size'] / 1e6:.1f}MB")
json.dump({"checked": ids, "new": manifest, "failed": failed}, open("out/manifest.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
print(f"::notice title=SHORTS done::ירדו {len(manifest)}, נכשלו {len(failed)}")
if todo and not manifest:
    sys.exit(1)

"""הקראת מדורי העלון ב-GitHub (כשההקראה בשרת נחסמת) -> out/<מדור>.mp3, נדחף לענף alontts-<מזהה>. הסוכן בשרת לוקח משם.
env: IID (מזהה מהאינדקס), EXTS (למשל 4,5,6,7,8), YM_TOKEN."""
import base64, os, re, shutil, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "server"))
import alon_agent as A
A.log = lambda *a: print("[alontts]", *a, flush=True)
iid, exts = os.environ["IID"], [x.strip() for x in os.environ["EXTS"].split(",") if x.strip()]
e = A.pending({"finished": []})[iid]
pdf = base64.b64decode(re.sub(r"\s", "", "".join(A.get_text(e["parts"][i]) for i in range(1, e["n"] + 1))))
text = A.pdf_text(pdf)
name, spoken = A.parasha(text)
secs = A.split_sections(text)
os.makedirs("out", exist_ok=True)
for ext in exts:
    if ext not in secs or ext in A.SKIP or ext == A.JOKES:
        print("skip", ext)
        continue
    title, body = secs[ext]
    p = A.render(f"עלון לשבת{', ' + spoken if spoken else ''}. {title}. " + A.speakable(body), A.RATE)
    shutil.move(p, f"out/{ext}.mp3")
    print("::notice title=ALONTTS::", ext, title, os.path.getsize(f"out/{ext}.mp3") // 1024, "KB", round(os.path.getsize(f"out/{ext}.mp3") / 3000 / 60, 1), "min")

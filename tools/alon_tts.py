"""הקראת מדורי העלון ב-GitHub (כשההקראה בשרת נחסמת) -> out/<מדור>.mp3, נדחף לענף alontts-<מזהה>. הסוכן בשרת לוקח משם.
env: IID (מזהה מהאינדקס), EXTS (למשל 4,5,6,7,8), YM_TOKEN."""
import asyncio, base64, os, random, re, subprocess, sys, time
import edge_tts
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
T0, LIMIT = time.time(), 45 * 60
stat = {"ok": 0, "fail": 0}


async def one(i, part, sem):
    """(24/12) קטע קצר עם הרבה ניסיונות קצרים - השירות של מיקרוסופט מחזיר לפעמים No audio."""
    p = f"/tmp/c{i:03d}.mp3"
    while time.time() - T0 < LIMIT:
        async with sem:
            try:
                await asyncio.wait_for(edge_tts.Communicate(part, A.VOICE, rate=A.RATE).save(p), 120)
                heb = len(re.findall(r"[א-ת]", part))
                if os.path.getsize(p) > 1000 and os.path.getsize(p) / 6000 > heb / 30:
                    stat["ok"] += 1
                    return p
            except Exception as ex:  # noqa: BLE001
                stat["last"] = type(ex).__name__ + " " + str(ex)[:60]
            stat["fail"] += 1
        await asyncio.sleep(random.uniform(4, 15))
    raise SystemExit(f"::error title=ALONTTS::קטע {i} לא הוקרא {stat}")


async def section(text):
    sem = asyncio.Semaphore(4)
    return await asyncio.gather(*[one(i, p, sem) for i, p in enumerate(A.small_chunks(text))])


for ext in exts:
    if ext not in secs or ext in A.SKIP or ext == A.JOKES:
        print("skip", ext)
        continue
    title, body = secs[ext]
    parts = asyncio.run(section(f"עלון לשבת{', ' + spoken if spoken else ''}. {title}. " + A.speakable(body)))
    with open("/tmp/all.mp3", "wb") as o:
        for p in parts:
            o.write(open(p, "rb").read())
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", "/tmp/all.mp3", "-ac", "1", "-ar", "16000", "-b:a", "24k", f"out/{ext}.mp3"], check=True)
    print("::notice title=ALONTTS::", ext, title, len(parts), "parts", stat, round(os.path.getsize(f"out/{ext}.mp3") / 3000 / 60, 1), "min", flush=True)

"""העלאה ידנית של פרקים ישנים מתוכנית 103FM לשלוחה (הסוכן בשרת מעלה רק את החדש ביותר).
env: PAGE = כתובת דף התוכנית (ברירת מחדל: הרב אפרים בן צבי), LISTN = כמה פרקים להדפיס,
     ITEMS = "מזהה=מספר קובץ,..." להעלאה, FOLDER = תיקייה בקו. בלי ITEMS - רק הדפסה."""
import os, re, subprocess, sys
sys.path.insert(0, "server")
import radio_agent as R  # noqa: E402

R.ffmpeg = lambda: "ffmpeg"  # בגיטהאב: מ-apt
page = os.environ.get("PAGE") or R.EFR_PAGE
folder = os.environ.get("FOLDER") or "/2/1/4"
want = dict(x.split("=") for x in (os.environ.get("ITEMS") or "").split(",") if "=" in x)
items = R.site103(page, r"התוכנית המלאה|\d{1,2} ב[א-ת]+ 20\d\d")
print("AGENT", [i[:2] for i in R.efr()][:3])
print("FOUND", len(items))
for iid, title, url in items[:int(os.environ.get("LISTN") or 12)]:
    try:
        mp3 = R.p103_mp3(url[5:])
        h = subprocess.run(["curl", "-sSIL", "-m", "60", "-A", R.UA, mp3], capture_output=True, text=True).stdout
        size = (re.findall(r"(?i)content-length: (\d+)", h) or ["?"])[-1]
        code = (re.findall(r"HTTP/\S+ (\d+)", h) or ["?"])[-1]
        mod = (re.findall(r"(?i)last-modified: (.*)", h) or [""])[-1].strip()
    except Exception as e:  # noqa: BLE001
        mp3, size, code, mod = "-", "?", str(e)[:80], ""
    print("EP", iid, "|", title, "|", mp3.rsplit("/", 1)[-1], "|", code, size, mod)
bad = 0
for iid, slot in want.items():
    it = next((i for i in items if i[0] == iid), None)
    if not it or not re.fullmatch(r"\d{3}", slot):
        print("MISSING", iid, slot); bad += 1; continue
    names = {f.get("name") for f in R.ym("GetIVR2Dir", path="ivr2:" + folder).get("files") or []}
    if f"{slot}.wav" in names:
        print("EXISTS", folder, slot, "- not overwriting"); bad += 1; continue
    R.next_slot = lambda f, k, s=slot: s  # מספר קובץ קבוע, בלי מחיקת ישנים
    for n in range(3):
        try:
            R.upload(it[2], folder, 99, it[1]); print("DONE", it[1], folder, slot); break
        except Exception as e:  # noqa: BLE001
            print("FAIL", n + 1, it[1], str(e)[:200])
    else:
        bad += 1
sys.exit(1 if bad else 0)

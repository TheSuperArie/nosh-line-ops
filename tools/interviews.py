"""(11/12) ראיונות מעניינים -> שלוחה 4/2. רץ 3 פעמים ביום (interviews.yml): בודק את הסרטונים של היום בערוצי החדשות
ביוטיוב (RSS), בוחר ראיונות (לפי הכותרת), מדרג לפי צפיות לשעה, ומעלה 2 בכל ריצה - עד 6 ביום.
לפני כל ראיון הקריין אומר את הכותרת ומאיזה ערוץ. ההעלאה עצמה = tools/patriots.py (אותה דרך של הפטריוטים).
DRY=1 = רק מדפיס את הדירוג, בלי להעלות."""
import html, json, os, re, subprocess, sys, time, urllib.parse, urllib.request
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

API = "https://www.call2all.co.il/ym/api/"
KEY = os.environ.get("YM_TOKEN", "").strip()
IL = ZoneInfo("Asia/Jerusalem")
FOLDER = "/4/1"  # (17/12) ראיונות וכתבות עברו ל-4/1, ערוץ הכנסת ל-4/2
DONE = "ivr2:/AgentCode/interesting_done.json"
STATE = "ivr2:/AgentCode/interviews_state.json"
PER_RUN = int(os.environ.get("PER_RUN") or 2)
DAY_MAX = int(os.environ.get("DAY_MAX") or 15)
KEEP = os.environ.get("KEEP") or "40"  # (16/12) יותר ראיונות ביום
DRY = os.environ.get("DRY") == "1"
MIN_SEC, MAX_SEC = 2 * 60, 90 * 60  # (17/12) גם כתבות (קצרות יותר) - מינימום 2 דק'

CHANNELS = {  # מזהה ערוץ -> איך הקריין קורא לו
    "UCKEImtWikw9usC1pl_9m1nQ": "ערוץ 14",
    "UC_HwfTAcjBESKZRJq6BTCpg": "כאן חדשות",
    "UCvQmPpU20hw1Trss_CVwaew": "חדשות 13",
    "UCisowXt5wZkp2sR3rFh9lnQ": "איי עשרים וארבע ניוז",
    "UCW4jrUdKsLeZ42v0oonhMXA": "103 אף אם",
    "UCdURFUatW3GUF_0k1F0tcxA": "ערוץ 7",
    "UCKK1JzwJzAVVJToQ4ezjDtg": "כיכר השבת",
    "UCK_gGpOaavwBZ9I4rmWs_QQ": "רדיו קול ברמה",
    "UCpSSzrovhI4fA2PQNItecUA": "וויי נט",
    "UCeF6zU4ao8B0HSkHe-ceA3w": "מקור ראשון",
}
IS_INTERVIEW = re.compile(r"ריאיון|ראיון|בריאיון|בראיון|מתראיינ|מראיינ|שובר שתיקה|שוברת שתיקה|באולפן|בשיחה עם|משוחח|interview"
                          r"|^[^:|]{3,40}:\s*[\"'״“]", re.I)
NOT = re.compile(r"שידור חי|התוכנית המלאה|התכנית המלאה|מהדורת|#shorts|פרומו|טריילר|live", re.I)


def ym(name, **p):
    p["token"] = KEY
    with urllib.request.urlopen(urllib.request.Request(API + name, data=urllib.parse.urlencode(p).encode()), timeout=60) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


def read_json(path, default):
    try:
        t = ym("GetTextFile", what=path).get("contents")
        return json.loads(t) if t else default
    except Exception:  # noqa: BLE001
        return default


def rss(ch):
    u = "https://www.youtube.com/feeds/videos.xml?channel_id=" + ch
    for i in range(3):
        try:
            return urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": "Mozilla/5.0"}), timeout=30).read().decode()
        except Exception as e:  # noqa: BLE001
            err = e
            time.sleep(3)
    print("rss failed", ch, err)
    return ""


def candidates(today):
    out = []
    now = time.time()
    for ch, cname in CHANNELS.items():
        ents = re.findall(r"<entry>(.*?)</entry>", rss(ch), re.S)
        print("RSS", cname, len(ents))
        for e in ents:
            if "/shorts/" in e:
                continue
            vid = re.search(r"<yt:videoId>(.*?)<", e).group(1)
            title = html.unescape(re.search(r"<title>(.*?)</title>", e).group(1))
            pub = datetime.fromisoformat(re.search(r"<published>(.*?)<", e).group(1)).astimezone(IL)
            views = int((re.search(r'views="(\d+)"', e) or [0, 0])[1])
            if pub.date() != today or not IS_INTERVIEW.search(title) or NOT.search(title):
                continue
            hours = max(1.0, (now - pub.timestamp()) / 3600)
            out.append({"vid": vid, "title": title, "ch": cname, "views": views, "pub": pub.strftime("%H:%M"),
                        "score": views / hours})
    return sorted(out, key=lambda c: -c["score"])


def duration(vid):
    """(16/12) עם כמה לקוחות (כמו patriots.py) - בלקוח ברירת המחדל yt-dlp החזיר לפעמים כלום."""
    tries = [(True, None), (True, "web_safari"), (True, "mweb"), (True, "tv"), (False, None), (False, "tv")]
    px = os.environ.get("IL_PROXY", "")
    for cookies, client in tries + ([(True, "PROXY")] if px else []):  # (16/12) ערוץ 14 חסום מחוץ לישראל -> מנהרה
        cmd = ["yt-dlp", "--skip-download", "--no-warnings", "--print", "%(duration)s"]
        if client == "PROXY":
            cmd += ["--proxy", px]
            client = None
        if client:
            cmd += ["--extractor-args", f"youtube:player_client={client}"]
        if cookies:
            cmd += ["--cookies", "/tmp/cookies.txt"]
        try:
            r = subprocess.run(cmd + ["https://www.youtube.com/watch?v=" + vid], capture_output=True, text=True, timeout=120)
            d = float((r.stdout.strip().splitlines() or ["0"])[-1] or 0)
            if d > 0:
                return d
            print(f"::warning title=DUR {client or 'default'} cookies={cookies}::{(r.stderr or r.stdout).strip()[-250:]}")
        except Exception as e:  # noqa: BLE001
            print("DUR error", client, e)
    return 0


def spoken(c):
    t = re.split(r"\s+\|\s+|\s+I\s+", c["title"])[0]
    if len(t) < 15:
        t = c["title"].replace("|", ",")
    t = t.replace('ח"כ', "חבר הכנסת").replace('רה"מ', "ראש הממשלה").replace('יו"ר', "יושב ראש")
    t = re.sub(r"[^\w\s\-.,:?!'()]", " ", t)
    return re.sub(r"\s+", " ", t).strip(" -,") + ". מתוך " + c["ch"]


def main():
    now = datetime.now(IL)
    today = datetime.strptime(os.environ["DAY"], "%Y-%m-%d").date() if os.environ.get("DAY") else now.date()
    st = read_json(STATE, {})
    done = set(read_json(DONE, []))
    got = st.get(str(today), [])
    if os.environ.get("VIDS"):  # (16/12) הסוכן בשרת כבר בחר (Gemini: ראיון + בדיקת טריות) - רק אורך והעלאה
        cands = [c for c in json.loads(os.environ["VIDS"]) if c["vid"] not in done]
        for c in cands:
            c.setdefault("score", 0); c.setdefault("views", 0); c.setdefault("pub", "")
    else:
        cands = [c for c in candidates(today) if c["vid"] not in done]
    for c in cands[:15]:
        print(f"CAND {c['score']:9.0f} {c['views']:7d} {c['pub']} {c['ch']} | {c['title'][:90]} | {c['vid']}")
    room = min(PER_RUN, DAY_MAX - len(got))
    if room <= 0:
        print(f"::notice title=INTERVIEWS42::כבר עלו היום {len(got)} ראיונות")
        return
    pick = []
    for c in cands:
        if len(pick) >= room:
            break
        d = duration(c["vid"])
        print("DUR", c["vid"], d)
        if MIN_SEC <= d <= MAX_SEC or (d == 0 and os.environ.get("VIDS")):  # (16/12) השרת כבר בחר; אורך לא ידוע -> מעלים
            pick.append(c)
    print(f"::notice title=INTERVIEWS42::{len(cands)} מועמדים, נבחרו {len(pick)}: " + " / ".join(c["title"][:50] for c in pick))
    if DRY or not pick:
        return
    for c in reversed(pick):  # הכי מעניין עולה אחרון = נשמע ראשון
        env = {**os.environ, "VID": c["vid"], "FOLDER": FOLDER, "KEEP": KEEP, "DONE": DONE, "LABEL": "INTERVIEWS42",
               "INTRO": "title", "TITLES": json.dumps({c["vid"]: spoken(c)}, ensure_ascii=False), "PL": "", "WATCH": ""}
        if subprocess.run([sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), "patriots.py")], env=env).returncode == 0:
            got.append(c["vid"])
            st[str(today)] = got
            st = {k: v for k, v in st.items() if k >= str(today - timedelta(days=7))}
            ym("UploadTextFile", what=STATE, contents=json.dumps(st))


if __name__ == "__main__":
    main()

"""טורי סוף השבוע - סריקת הכותבים, מייל בחירה (וי), בניית PDF להדפסה.
שלבים (STEP):
  scan  - שישי 7:00 / 9:00 / 10:00 (ARG = השעה). המייל נשלח רק כשכל הכותבים עלו, או ב-10:00 עם מה שיש.
          ARG=test - בדיקה: חלון של 6 ימים אחורה ושליחה מיד.
  build - אחרי "שלח" בדף הבחירה (Make): V = "week|i0,i3,...|A5|A4", S = חתימה.
          4th part: G = שליחה לקבוצה, V = "בדוק ותקן" (בדיקה מחדש + טורים שעלו מאוחר), N = בלי מייל (בדיקה ידנית).
          כל בנייה עוברת בדיקה מול האתר (ותיקון AI אם יש secret בשם GEMINI_API_KEY) לפני השליחה.
  probe - בדיקת אתרים (ARG = כתובות מופרדות ב-;;)."""
import os, re, sys, json, html, time, hmac, hashlib, base64, smtplib, difflib
from datetime import datetime, timedelta, date
from email.message import EmailMessage
from email.utils import make_msgid
from urllib.parse import urljoin, quote
from zoneinfo import ZoneInfo
import requests

IL_TZ = ZoneInfo("Asia/Jerusalem")
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36",
      "Accept-Language": "he-IL,he;q=0.9,en;q=0.5"}
IL_PROXY = "socks5h://127.0.0.1:1055"
STATE = "/tmp/state.json"
# מאגר ציבורי: ההגדרות רק מ-secrets. COLUMNS_CFG = שורות key=value (user / link / click), GMAIL_APP_PASSWORD לחוד
_CFG = dict(l.split("=", 1) for l in os.environ.get("COLUMNS_CFG", "").replace("\r", "").split("\n") if "=" in l)
_CFG = {k.strip(): v.strip() for k, v in _CFG.items()}
GMAIL_USER = os.environ.get("GMAIL_USER") or _CFG.get("user", "")
GMAIL_PASS = (os.environ.get("GMAIL_APP_PASSWORD") or _CFG.get("pass", "")).replace(" ", "").strip()
SECRET = os.environ.get("LINK_SECRET") or _CFG.get("link", "")
CLICK_URL = os.environ.get("MAKE_CLICK_URL") or _CFG.get("click", "")
# נמענים נוספים (כל אחד מקבל מייל בחירה משלו וקובץ משלו). secret COLUMNS_ALSO = כתובות מופרדות בפסיק/שורה
_ALSO = (os.environ.get("COLUMNS_ALSO", "") + "," + _CFG.get("also", "")).replace("\n", ",").replace(";", ",")
RECIPIENTS = [GMAIL_USER] + [a.strip() for a in _ALSO.split(",") if "@" in a and a.strip().lower() != GMAIL_USER.lower()]
# קבוצת "שלח לכל שאר הנמענים" (עותק נסתר). secret COLUMNS_GROUP = כתובות מופרדות בפסיק/שורה (או שורת group= ב-COLUMNS_CFG)
_GRP = (os.environ.get("COLUMNS_GROUP", "") + "," + _CFG.get("group", "")).replace("\n", ",").replace(";", ",")
GROUP = list(dict.fromkeys(a.strip() for a in _GRP.split(",") if "@" in a and a.strip().lower() != GMAIL_USER.lower()))
# מנויים קבועים (20/12): מקבלים כל שישי אוטומטית רק כותבים מסוימים, בלי מייל בחירה.
# secret COLUMNS_SUBS = שורה לכל מנוי: כתובת=כותב, כותב[|A4][|notoc]   (ברירת מחדל חוברת A5 עם תוכן עניינים)
SUBS = []
for _l in os.environ.get("COLUMNS_SUBS", "").replace("\r", "").replace(";", "\n").split("\n"):
    if "=" in _l and "@" in _l.split("=", 1)[0]:
        _a, _w = _l.split("=", 1)
        _w, *_f = _w.split("|")
        _f = {x.strip().upper() for x in _f}
        SUBS.append((_a.strip(), [x.strip() for x in _w.split(",") if x.strip()], "A4" if "A4" in _f else "A5",
                     not ({"NOTOC", "בלי תוכן"} & _f)))
SUB_NOTE = "נשלח אליך אוטומטית מאריה כל יום שישי בבוקר. שבת שלום!"
BCC_CHUNK = 90  # ג'ימייל דרך SMTP: עד 100 נמענים להודעה (ועד ~500 ביום)
_il_ok = None

# ---------- הכותבים ----------
# מקורות: ("ih", שם) ישראל היום | ("mr", מזהה) מקור ראשון | ("maariv", דף) מעריב | ("ynet", None) ידיעות (RSS) |
#          ("haaretz", None) הארץ | ("be7", שם) בשבע
# 12/12 הוסרו לבקשת אריה: אנה ברסקי (כתבת, אין טור), אלון בן דוד, אריה אלדד, יוסי יהושע (לא נמצאו אף פעם), יוסי ורטר (בתשלום)
WRITERS = [
    ("עמית סגל", "ישראל היום", [("ih", "עמית-סגל")]),
    ("יואב לימור", "ישראל היום", [("ih", "יואב-לימור")]),
    ("אראל סג״ל", "ישראל היום", [("ih", "אראל-סגל")]),
    ("עירית לינור", "ישראל היום", [("ih", "עירית-לינור")]),
    ("מתי טוכפלד", "מעריב", [("maariv", "mati-tuchfeld-59682"), ("ih", "מתי-טוכפלד")]),
    ("קלמן ליבסקינד", "מקור ראשון", [("mr", "76497")]),
    ("חגי סגל", "מקור ראשון", [("mr", "72478")]),
    ("בן כספית", "מעריב", [("maariv", "ben-caspit-3775")]),
    ("נתן זהבי", "מעריב", [("maariv", "natan-zahavi-32")]),
    ("אבי בניהו", "מעריב", [("maariv", "avi-benayahu-9")]),
    ("נחום ברנע", "ידיעות אחרונות", [("ynet", None)]),
    ("סימה קדמון", "ידיעות אחרונות", [("ynet", None)]),
    ("בן-דרור ימיני", "ידיעות אחרונות", [("ynet", None)]),
    ("עמנואל שילה", "בשבע", [("be7", "עמנואל-שילה")]),
    ("אבישי גרינצייג", "בשבע", [("be7", "אבישי-גרינצייג")]),
    ("יאיר יעקבי", "בשבע - אתנחתא", [("be7", "יאיר-יעקבי")]),
    ("דביר שרייבר", "בשבע - אתנחתא", [("be7", "דביר-שרייבר")]),
    ("ינון מגל", "עולם קטן", [("okn", None)]),
    ("יותם זמרי", "עולם קטן", [("okn", None)]),
    ("שלמה פילבר", "עולם קטן", [("okn", None)]),
]
PAPER_ORDER = ["ישראל היום", "JNS", "מקור ראשון", "מעריב", "ידיעות אחרונות", "הארץ", "בשבע", "בשבע - אתנחתא", "עולם קטן"]
NEEDS_IL = ("ih", "mr")
# טורי מגזין שעולים לאתר כבר ברביעי בערב - מחפשים מרביעי בצהריים
EARLY = {"עירית לינור", "אראל סג״ל"}


# ---------- רשת ----------
def il_available() -> bool:
    global _il_ok
    if _il_ok is None:
        try:
            requests.get("https://ipinfo.io/country", proxies={"https": IL_PROXY, "http": IL_PROXY}, timeout=8)
            _il_ok = True
        except Exception:  # noqa: BLE001
            _il_ok = False
        print(f"::notice title=IL proxy::{_il_ok}", flush=True)
    return _il_ok


def fetch(url: str, il: bool = False, tries: int = 2) -> tuple[int, str]:
    """GET עם דפדפן מזויף; אם חסום/ריק מחו"ל - שוב דרך השרת בישראל."""
    last = (0, "")
    for via_il in ([True, False] if il else [False, True]):
        if via_il and not il_available():
            continue
        px = {"https": IL_PROXY, "http": IL_PROXY} if via_il else None
        for _ in range(tries):
            try:
                r = requests.get(url, headers=UA, proxies=px, timeout=25)
                if not r.encoding or r.encoding.lower() == "iso-8859-1":
                    r.encoding = r.apparent_encoding
                last = (r.status_code, r.text)
                if r.status_code == 200 and len(r.text) > 2000:
                    return last
                if r.status_code == 404:
                    return last
            except Exception as e:  # noqa: BLE001
                last = (0, f"ERR {type(e).__name__}: {e}")
            time.sleep(1)
    return last


# ---------- פענוח כתבה ----------
def _walk(o):
    if isinstance(o, dict):
        yield o
        for v in o.values():
            yield from _walk(v)
    elif isinstance(o, list):
        for v in o:
            yield from _walk(v)


def ld_article(page: str) -> dict:
    best = {}
    for m in re.finditer(r'<script[^>]+application/ld\+json[^>]*>(.*?)</script>', page, re.S | re.I):
        try:
            data = json.loads(m.group(1).strip(), strict=False)
        except Exception:  # noqa: BLE001
            continue
        for d in _walk(data):
            t = d.get("@type")
            t = " ".join(t) if isinstance(t, list) else str(t or "")
            if "Article" in t and d.get("headline"):
                if len(json.dumps(d, ensure_ascii=False)) > len(json.dumps(best, ensure_ascii=False)):
                    best = d
    return best


def authors_of(ld: dict) -> str:
    a = ld.get("author")
    out = []
    for x in (a if isinstance(a, list) else [a]):
        if isinstance(x, dict):
            out.append(str(x.get("name", "")))
        elif x:
            out.append(str(x))
    return " , ".join(out)


def parse_date(s: str):
    if not s:
        return None
    s = s.strip().replace("Z", "+00:00")
    s = re.sub(r"\.(\d{6})\d*", r".\1", s)
    try:
        d = datetime.fromisoformat(s)
    except ValueError:
        try:
            d = datetime.strptime(s[:19], "%Y-%m-%dT%H:%M:%S")
        except ValueError:
            return None
    if d.tzinfo is None:
        d = d.replace(tzinfo=IL_TZ)
    return d.astimezone(IL_TZ)


def meta(page: str, name: str) -> str:
    m = re.search(r'<meta[^>]+(?:property|name)="%s"[^>]+content="([^"]*)"' % re.escape(name), page)
    if not m:
        m = re.search(r'<meta[^>]+content="([^"]*)"[^>]+(?:property|name)="%s"' % re.escape(name), page)
    return html.unescape(m.group(1)) if m else ""


JUNK = re.compile(r"(להצטרפות|הצטרפו ל|לקבוצת ה|מצאתם טעות|טעינו\? נתקן|לכל הטורים|קראו עוד|הורידו את האפליקציה|"
                  r"תגובות לכתבה|לחצו כאן|עקבו אחרינו|ניוזלטר|כל הזכויות שמורות|^צילום:|^\(צילום)")
# תוויות של האתר שנשארו כפסקה קצרה לבד (20/11: נמצאו בקובץ של 13/11)
LABEL = re.compile(r"^(הכי מעניין|עוד כתבות בנושא|כתבות נוספות(?: בנושא)?|אולי יעניין אתכם|מומלצים|הכי נקראים|לתגובות|תגובות)\s*:?\s*\S{0,60}$")


def _norm(x: str) -> str:
    return re.sub(r"\W+", "", x)


def html_sequence(page: str, ref: str, cur: int = 0) -> list:
    """פסקאות + כותרות ביניים לפי סדר ה-HTML בתוך <article> (מעריב: הפסקה הראשונה וכותרות הביניים חסרות ב-articleBody).
    מוחזר רק אם רוב הפסקאות נמצאות גם בטקסט הייחוס (articleBody / trafilatura) - אחרת [] (לא נוגעים)."""
    m = re.search(r"<article\b.*?</article>", page, re.S)
    if not m:
        return []
    seq, started = [], False
    for tag, inner in re.findall(r"<(h[2-4]|p)\b[^>]*>(.*?)</\1>", m.group(0), re.S):
        t = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", "", inner))).strip()
        if not t:
            continue
        if tag == "p" and len(t) > 25:
            seq.append(t)
            started = True
        elif tag in ("h3", "h4") and started and len(t) < 120:
            seq.append("§§" + t)
    ps = [x for x in seq if not x.startswith("§§")]
    rn = _norm(ref)
    hit = sum(1 for x in ps if _norm(x)[:40] in rn)
    # רק אם זה לא מאבד טקסט ביחס למה שכבר חולץ (במעריב לפעמים חלק מהגוף לא ב-<p>)
    if len(ps) >= 4 and hit >= 0.7 * len(ps) and sum(len(x) for x in ps) >= 0.97 * cur:
        while seq and seq[-1].startswith("§§"):
            seq.pop()
        return seq
    return []


def ab_paras(ab: str, page: str, min_cover: float = 0.6) -> list:
    """פסקאות מתוך articleBody (JSON-LD): לפי שורות, או לפי <p> בדף, או חיתוך לפי משפטים."""
    ab = html.unescape(re.sub(r"<[^>]+>", "\n", ab)).strip()
    paras = []
    if "\n" in ab:
        paras = [p.strip() for p in re.split(r"\n+", ab) if p.strip()]
    else:  # גוף בלי שבירת שורות: לוקחים את הפסקאות מה-HTML של הדף
        flat = re.sub(r"\s+", " ", ab)
        hp = [re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", "", p))).strip()
              for p in re.findall(r"<p[^>]*>(.*?)</p>", page, re.S)]
        hp = [p for p in hp if len(p) > 25 and p in flat]
        if sum(len(p) for p in hp) > min_cover * len(flat):
            paras = hp
        else:
            sents = re.split(r"(?<=[.!?״\"])\s+", flat)
            paras, cur = [], ""
            for x in sents:
                cur = (cur + " " + x).strip()
                if len(cur) > 450:
                    paras.append(cur)
                    cur = ""
            if cur:
                paras.append(cur)
    return paras


def body_paragraphs(page: str, ld: dict) -> list:
    paras = []
    try:
        import trafilatura
        t = trafilatura.extract(page, include_comments=False, include_tables=False, include_images=False,
                                favor_precision=True, deduplicate=False) or ""
        paras = [p.strip() for p in t.split("\n") if p.strip()]
    except Exception as e:  # noqa: BLE001
        print("trafilatura:", e)
    ab = (ld.get("articleBody") or "").strip()
    if not ab:
        m = re.search(r'"articleBody"\s*:\s*"((?:[^"\\]|\\.)*)"', page)
        if m:
            try:
                ab = json.loads('"' + m.group(1) + '"')
            except Exception:  # noqa: BLE001
                ab = ""
    if ab and len(re.sub(r"<[^>]+>", "", ab)) > 1.03 * sum(len(p) for p in paras):  # גם פסקה אחת שחסרה
        paras = ab_paras(ab, page)
    seq = html_sequence(page, re.sub(r"<[^>]+>", " ", ab) if ab else " ".join(paras), sum(len(x) for x in paras))
    if seq:
        paras = seq
    if ab and paras:  # בדיקת שלמות מול articleBody: משפטים שלא נכנסו (רשימה ממוספרת / פסקה מחוץ ל-<p>) נכנסים במקומם
        abt = html.unescape(re.sub(r"<[^>]+>", "\n", ab))
        abt = re.sub(r"https?://\S+", " ", abt).replace("\u200f", " ")
        sents = [x.strip() for x in re.split(r"(?<=[.!?:])\s+|\n+", abt) if len(_norm(x)) > 25]
        pn = [_norm(x) for x in paras]
        pos, groups = -1, {}
        for x in sents:
            nx = _norm(x)
            key, tail = nx[:35], nx[-35:]  # גם תחילת המשפט וגם סופו צריכים להופיע

            def _has(k):
                return key in pn[k] and tail in pn[k]
            k = next((k for k in range(max(pos, 0), len(pn)) if _has(k)), None)
            if k is None:
                k = next((k for k in range(len(pn)) if _has(k)), None)
            if k is None:
                groups.setdefault(pos, []).append(x)
            else:
                pos = max(pos, k)
        lost = sum(len(x) for g in groups.values() for x in g)
        if lost > 0.08 * len(abt):  # רק חוסר גדול (רשימה ממוספרת שלמה); מתחת לזה - הבדלי ניסוח/פיצול ולא כדאי להכפיל
            print(f"  (articleBody merge: {lost} missing chars inserted)", flush=True)
            out = []
            for k in range(-1, len(paras)):
                if k >= 0:
                    out.append(paras[k])
                cur = ""
                for x in groups.get(k, []):
                    cur = (cur + " " + x).strip()
                    if len(cur) > 600:
                        out.append(cur)
                        cur = ""
                if cur:
                    out.append(cur)
            paras = out
    clean = []
    for p in paras:
        p = re.sub(r"\s+", " ", p).strip()
        # 01/01 (כספית): כיתוב תמונה שנכנס לאמצע פסקה - "תיעוד הדירה ... (צילום: דוברות הליכוד)"
        p = re.sub(r"(^|(?<=[.!?])\s)[^.!?()]{3,90}\(\s*צילו(?:ם|מים)\s*:[^()]{2,50}\)\s*", r"\1", p).strip()
        p = re.sub(r"^(§§\d+\.)(?=[^\s\d])", r"\1 ", p)
        # 01/01: מייל הכותב / סימן סוף (¿ ■) שנדבקו לסוף הפסקה האחרונה (כספית, בניהו, ימיני)
        p = re.sub(r"(?:\s*[\w.+-]+@[\w-]+(?:\.[\w-]+)+|\s+[¿■□▪◼●])+\s*$", "", p)
        if p.startswith("§§"):  # כותרת ביניים
            if not (len(p) < 160 and JUNK.search(p)) and not LABEL.match(p[2:]):
                clean.append(p)
            continue
        if len(p) < 2 or (len(p) < 160 and JUNK.search(p)) or (len(p) < 80 and LABEL.match(p)) or re.match(r"^(טורים|מאמרים|כתבות) נוספים של [^.!?]{2,30}$", p) \
                or re.match(r"^[\w.+-]+@[\w-]+(\.[\w-]+)+$", p):
            continue
        # כפילות (פוסט מוטמע + אותו ציטוט בגוף, ציטוט מודגש שחוזר): משאירים רק את הראשון
        sents = re.split(r"(?<=[.!?])\s+", p)  # משפט שחוזר פעמיים ברצף בתוך פסקה
        p = " ".join(x for i, x in enumerate(sents) if i == 0 or len(x) < 25 or x != sents[i - 1])
        n = re.sub(r"\W+", "", p)
        # ציטוט מודגש שהופיע לפני הפסקה המלאה: מוחקים את הציטוט ומשאירים את הפסקה
        clean = clean[:-12] + [q for q in clean[-12:] if q.startswith("§§") or not (30 < len(_norm(q)) < len(n) and _norm(q) in n)]
        if any(n == re.sub(r"\W+", "", q) or (len(n) > 60 and (n in re.sub(r"\W+", "", q) or
               difflib.SequenceMatcher(None, n, re.sub(r"\W+", "", q)).ratio() > 0.9)) for q in clean[-12:]):
            continue
        clean.append(p)
    return fix_glued_heads(respace(drop_short_quotes(clean), page), page)


def drop_short_quotes(paras: list) -> list:
    """25/12 (לימור): ציטוט מודגש מקוצר (אותן מילים באותו סדר, עם השמטות) שיצא כפסקה כפולה ליד הפסקה המלאה."""
    def toks(x): return [t for t in (re.sub(r"\W+", "", w) for w in x.split()) if t]
    tk = [[] if p.startswith("§§") else toks(p) for p in paras]
    out = []
    for i, p in enumerate(paras):
        a = tk[i]
        dup = False
        if len(a) >= 12:
            for j in range(max(0, i - 4), min(len(paras), i + 5)):
                if j == i or len(tk[j]) <= len(a):
                    continue
                it = iter(tk[j])
                if all(any(x == y for y in it) for x in a):  # כל המילים, לפי הסדר, בתוך פסקה ארוכה יותר
                    dup = True
                    break
                # 01/01 (לימור): ציטוט מודגש בניסוח קצת שונה ("רה"מ" במקום "ראש הממשלה"), בלי סימן סוף משפט
                if not re.search(r"[.!?…:]\W*$", p):
                    sm = difflib.SequenceMatcher(None, a, tk[j], autojunk=False)
                    if sum(b.size for b in sm.get_matching_blocks()) >= 0.8 * len(a):
                        dup = True
                        break
        if dup:
            print(f"  (short pull-quote dropped: {p[:60]})", flush=True)
        else:
            out.append(p)
    return out


def respace(paras: list, page: str) -> list:
    """25/12 (זהבי): ירידת שורה (<br>) נעלמה והמילים נדבקו ("1לפני", "מלחמותאתה"). מחזירים רווחים מהמקור - רק רווחים, בלי לשנות תו."""
    t = page or ""
    for a, b in ((r"\\+u003c", "<"), (r"\\+u003e", ">"), (r"\\+u0026", "&"), (r"\\+[rnt]", " "), (r"\\+", "")):
        t = re.sub(a, b, t)
    t = re.sub(r"</?(?:br|p|div|li|h[1-6])\b[^>]*>", " ", t)
    t = html.unescape(re.sub(r"<[^>]+>", "", t))
    idx = [i for i, c in enumerate(t) if not c.isspace()]
    flat = "".join(t[i] for i in idx)
    out = []
    for p in paras:
        key = re.sub(r"\s+", "", p)
        best, k = p, flat.find(key) if len(key) > 30 and not p.startswith("§§") else -1
        while k >= 0:
            c = " ".join(t[idx[k]:idx[k + len(key) - 1] + 1].split())
            if len(c.split()) > len(best.split()):
                best = c
            k = flat.find(key, k + 1)
        out.append(best)
    return out


def split_mid_heads(paras: list, heads: list) -> list:
    """25/12 (כספית): כותרת ממוספרת ("2. חוזר למקום הפשע") שנשארה באמצע פסקה - מפצלים שם."""
    out = list(paras)
    for hd in heads:
        if not re.match(r"\d+[.)]\s*\S+", hd) or any(q.startswith("§§") and _norm(q) == _norm(hd) for q in out):
            continue
        rx = re.compile(r"(?<=[.!?\"”״])\s+" + r"\s+".join(map(re.escape, hd.split())) + r"[\s.:–-]+(?=\S)")
        hit = [(i, m) for i, p in enumerate(out) if not p.startswith("§§") for m in rx.finditer(p)]
        if len(hit) == 1:
            i, m = hit[0]
            out[i:i + 1] = [out[i][:m.start()].strip(), "§§" + hd, out[i][m.end():].strip()]
            print(f"  (mid subhead split: {hd})", flush=True)
    return out


def fix_glued_heads(paras: list, page: str) -> list:
    """18/12 (כספית): במיזוג articleBody כותרת ביניים (h3) נדבקה לתחילת פסקה ("לאן נעלמו הגייסות של נפתלי נקפוץ אחורה...")
    או נוצר קטע "כותרת + תחילת הפסקה הבאה". מפרידים לכותרת §§ ומוחקים כפילויות."""
    m = re.search(r"<article\b.*?</article>", page or "", re.S)
    blk = m.group(0) if m else (page or "")
    heads = []
    for inner in re.findall(r"<h[34]\b[^>]*>(.*?)</h[34]>", blk, re.S):
        t = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", "", inner))).strip()
        if t and len(t.split()) <= 8:
            heads.append(t)
    if not heads:
        return paras
    out = list(paras)
    for hd in heads:
        rx = re.compile(r"^" + r"\s+".join(map(re.escape, hd.split())) + r"[\s.:–-]+(?=\S)")
        for i, p in enumerate(out):
            if p.startswith("§§"):
                continue
            mm = rx.match(p)
            if not mm:
                continue
            rest = p[mm.end():].strip()
            nr = _norm(rest)[:40]
            dup = next((j for j, q in enumerate(out) if j != i and not q.startswith("§§") and len(nr) >= 30 and _norm(q).startswith(nr)), None)
            others = [j for j, q in enumerate(out) if q.startswith("§§") and _norm(q) == _norm(hd)]
            if dup is not None:  # "כותרת + תחילת הפסקה הבאה" - הקטע מיותר, הכותרת לפני הפסקה המלאה
                out[i] = ""
                if not others:
                    out.insert(dup, "§§" + hd)
            else:
                for j in others:
                    out[j] = ""
                out[i:i + 1] = ["§§" + hd, rest]
            print(f"  (glued subhead fixed: {hd})", flush=True)
            break
        out = [x for x in out if x]
    return split_mid_heads(out, heads)


def get_article(url: str, il: bool = False) -> dict:
    if "okn.co.il" in url and "#" in url:  # עולם קטן: טור מתוך ה-PDF של הגיליון
        return okn_article(url)
    st, page = fetch(url, il=il)
    if st != 200:
        return {"url": url, "err": f"http {st}"}
    a = _parse_article(url, page)
    if a.get("free") and sum(len(p.split()) for p in a["paras"]) < 150:
        # 01/01: בשבע החזיר 200 בלי גוף הכתבה (4 טורים נפלו בבנייה של איציק) - מנסים מהמסלול השני (ישראל/חו"ל)
        st2, page2 = fetch(url, il=not il)
        if st2 == 200:
            b = _parse_article(url, page2)
            nb = sum(len(p.split()) for p in b["paras"])
            print(f"::notice title=ALT ROUTE::{url} {sum(len(p.split()) for p in a['paras'])}w -> {nb}w", flush=True)
            if nb > sum(len(p.split()) for p in a["paras"]):
                a = b
    return a


def _parse_article(url: str, page: str) -> dict:
    ld = ld_article(page)
    title = html.unescape(ld.get("headline") or meta(page, "og:title") or "").strip()
    title = re.sub(r"\s*[|\-–]\s*(חדשות מעריב|ישראל היום|מעריב|הארץ|ynet|ידיעות אחרונות|מקור ראשון|בשבע|ערוץ 7|JNS)\s*$", "", title)
    sub = html.unescape(ld.get("description") or meta(page, "og:description") or meta(page, "description") or "").strip()
    d = parse_date(ld.get("datePublished") or meta(page, "article:published_time") or meta(page, "time") or "")
    free = ld.get("isAccessibleForFree")
    free = not (free is False or str(free).lower() == "false")
    auth = authors_of(ld) or meta(page, "author")
    paras = body_paragraphs(page, ld)
    if paras and sub:
        key = re.sub(r"[\s\[\]\.…]+", " ", sub).strip()[:60]
        first = re.sub(r"[\s\[\]\.…]+", " ", paras[0]).strip()
        if first == re.sub(r"[\s\[\]\.…]+", " ", sub).strip():
            paras = paras[1:]
        elif key and first.startswith(key):  # התקציר הוא רק תחילת הטור - לא מציגים אותו פעמיים
            sub = ""
        elif re.sub(r"\W+", "", re.sub(r"(\[\s*(\.\.\.|…)\s*\]|\.\.\.|…)\s*$", "", sub))[:40] and re.sub(r"\W+", "", paras[0]).startswith(
                re.sub(r"\W+", "", re.sub(r"(\[\s*(\.\.\.|…)\s*\]|\.\.\.|…)\s*$", "", sub))[:40]):
            sub = ""
    return {"url": url, "title": title, "sub": sub, "date": d.isoformat() if d else "", "author": auth,
            "free": free, "paras": paras, "page_has": page[:400000]}


def name_match(name: str, art: dict) -> bool:
    keys = [name, name.replace("-", " "), name.replace(" ", "-")]
    if name == "יאיר יעקבי":
        keys.append("יאיר יעקובי")
    a = art.get("author", "")
    if any(k in a for k in keys):
        return True
    # גרשיים בכל צורה (סג"ל / סג״ל / סג''ל / סגל)
    def _n(x): return re.sub(r"[\"'״׳]", "", x)
    if any(_n(k) in _n(a) for k in keys if k):
        return True
    # אין שם כותב במטא-דאטה: מחפשים בשורת הכותב בדף
    pg = art.get("page_has", "")
    return bool(not a or a in ("ערוץ 7", "בשבע", "מעריב", "ישראל היום")) and any(
        re.search(r'(?:rel="author"|writer|author|byline)[^<]{0,200}>[^<]{0,40}' + re.escape(k), pg) for k in keys)


# ---------- רשימות כתבות לפי מקור ----------
def links_for(src: str, arg) -> list:
    if src == "ih":
        st, pg = fetch(f"https://www.israelhayom.co.il/writer/{quote(arg)}", il=True)
        urls = re.findall(r'href="(/(?:[a-z0-9_-]+/)+article/\d+)"', pg)
        return [("https://www.israelhayom.co.il" + u, True) for u in urls]
    if src == "mr":
        st, pg = fetch(f"https://www.makorrishon.co.il/writer/{arg}", il=True)
        urls = re.findall(r'href="(/(?:[a-z0-9_-]+/)*article/\d+)"', pg)
        # 25/12 (חגי סגל): לפעמים הדף מגיע בלי קישורים, רק נתוני JSON - לוקחים משם את מספרי הכתבות
        have = {u.rsplit("/", 1)[1] for u in urls}
        for i in dict.fromkeys(re.findall(r'/article/(\d{5,8})\\*"', pg)):
            if i not in have:
                urls.append(f"/news/article/{i}")
        return [("https://www.makorrishon.co.il" + u, True) for u in urls]
    if src == "maariv":
        st, pg = fetch(f"https://www.maariv.co.il/journalists/{arg}")
        urls = re.findall(r'href="((?:https://www\.maariv\.co\.il)?/[a-z0-9/_-]+/article-\d+)"', pg, re.I)
        return [(urljoin("https://www.maariv.co.il/", u), False) for u in urls]
    if src == "page":
        url, rx = arg
        st, pg = fetch(url)
        return [(u, False) for u in re.findall(rx, pg)]
    if src == "be7":
        st, pg = fetch(f"https://be7.co.il/writer/{quote(arg)}/")
        urls = re.findall(r'href="(https://be7\.co\.il/\d+/)"', pg)
        return [(u, False) for u in urls]
    return []


_ynet_cache = None


def ynet_items(since: datetime) -> list:
    """ידיעות: כל הכתבות מהמוסף לשבת ומהעיתון מאז תחילת החלון (עם שם הכותב)."""
    global _ynet_cache
    if _ynet_cache is not None:
        return _ynet_cache
    seen, out = set(), []
    for feed in ("11636", "3630", "194"):
        st, x = fetch(f"https://www.ynet.co.il/Integration/StoryRss{feed}.xml")
        for it in re.findall(r"<item>(.*?)</item>", x, re.S):
            link = re.search(r"<link><!\[CDATA\[(.*?)\]\]>", it)
            pub = re.search(r"<pubDate><!\[CDATA\[(.*?)\]\]>", it)
            if not link:
                continue
            u = link.group(1).strip()
            try:
                d = datetime.strptime(pub.group(1).strip(), "%a, %d %b %Y %H:%M:%S %z") if pub else None
            except ValueError:
                d = None
            if u in seen or (d and d < since - timedelta(hours=12)):
                continue
            seen.add(u)
            out.append(u)
    print(f"::notice title=ynet::{len(out)} items since {since:%d/%m %H:%M}", flush=True)
    arts = []
    for u in out[:70]:
        a = get_article(u)
        if not a.get("err"):
            a.pop("page_has", None)
            arts.append(a)
    _ynet_cache = arts
    return arts


def haaretz_links(name: str) -> list:
    res = []
    for page_url in ("https://www.haaretz.co.il/news/politics", "https://www.haaretz.co.il/opinions", "https://www.haaretz.co.il/"):
        st, pg = fetch(page_url)
        for m in re.finditer(re.escape(name), pg):
            before = pg[max(0, m.start() - 6000):m.start()]
            hrefs = re.findall(r'href="((?:https://www\.haaretz\.co\.il)?/[^"]*ty-article[^"]*?/[0-9a-f]{8}-[0-9a-f-]{27})"', before)
            if hrefs:
                u = urljoin("https://www.haaretz.co.il/", hrefs[-1])
                if u not in res:
                    res.append(u)
        if res:
            break
    return res[:4]


# ---------- עולם קטן (sheets.okn.co.il): הגיליון השבועי כ-PDF, הטורים נחתכים מתוכו ----------
OKN_HOME = "https://sheets.okn.co.il/"
_okn = {}


def _okn_bytes(url: str) -> bytes:
    try:
        r = requests.get(url, headers=UA, timeout=120)
        r.raise_for_status()
    except Exception as e:  # noqa: BLE001
        print("okn direct failed:", e, "- trying IL", flush=True)
        r = requests.get(url, headers=UA, timeout=180, proxies={"http": IL_PROXY, "https": IL_PROXY})
        r.raise_for_status()
    return r.content


def okn_issue(fri: date):
    """(pdf_url, כותרת הגיליון) של הגיליון של השבוע, או None."""
    if fri in _okn:
        return _okn[fri]
    _okn[fri] = None
    try:
        home = _okn_bytes(OKN_HOME).decode("utf-8", "replace")
    except Exception as e:  # noqa: BLE001
        print("::warning title=OKN::home", e, flush=True)
        return None
    best = None
    for u in set(re.findall(r'href="(https://sheets\.okn\.co\.il/sheets/[^"]+)"', home)):
        m = re.search(r"גיליון-(\d+)", requests.utils.unquote(u))
        if m and (not best or int(m.group(1)) > best[0]):
            best = (int(m.group(1)), u)
    if not best:
        return None
    parsha, _ = parsha_and_date(fri)
    slug = requests.utils.unquote(best[1])
    if parsha and parsha.split()[0].split("-")[0] not in slug:
        print(f"::notice title=OKN::latest issue {slug} is not פרשת {parsha} yet", flush=True)
        return None
    page = _okn_bytes(best[1]).decode("utf-8", "replace")
    for b in re.findall(r"FB3D_CLIENT_DATA[^']{0,60}'([A-Za-z0-9+/=]+)'", page):
        try:
            data = json.loads(base64.b64decode(b))
        except Exception:  # noqa: BLE001
            continue
        for post in (data.get("posts") or {}).values():
            pdf = ((post or {}).get("data") or {}).get("guid", "")
            if pdf.lower().endswith(".pdf"):
                _okn[fri] = (pdf, html.unescape(post.get("title", "")))
                return _okn[fri]
    return None


def _okn_doc(pdf: str):
    import fitz  # pymupdf
    key = "doc:" + pdf
    if key not in _okn:
        _okn[key] = fitz.open(stream=_okn_bytes(pdf), filetype="pdf")
    return _okn[key]


def okn_article(url: str) -> dict:
    pdf, _, name = url.partition("#")
    name = requests.utils.unquote(name)
    try:
        ex = okn_extract(_okn_doc(pdf), name)
    except Exception as e:  # noqa: BLE001
        return {"url": url, "err": f"okn {type(e).__name__}: {e}"}
    if not ex:
        return {"url": url, "err": "okn: writer not in issue"}
    paras = okn_paragraphs(ex)
    m = re.search(r"/uploads/(\d{4})/(\d{2})/", pdf)
    return {"url": url, "title": " ".join(ex["title"].split()), "sub": " ".join(ex["sub"].split()),
            "date": _okn.get("date:" + pdf) or datetime.combine(week_friday(datetime.now(IL_TZ)), datetime.min.time(), IL_TZ).replace(hour=6).isoformat(),
            "author": name, "free": True, "paras": paras}


def okn_find(name: str, since: datetime):
    fri = (since + timedelta(days=1)).date()
    iss = okn_issue(fri)
    if not iss:
        return None
    _okn["date:" + iss[0]] = datetime.combine(fri, datetime.min.time(), IL_TZ).replace(hour=6).isoformat()
    a = okn_article(iss[0] + "#" + quote(name))
    if a.get("err"):
        print(f"::notice title=OKN {name}::{a['err']}", flush=True)
        return None
    return a


OKN_BODY = "FrankRuhl"
def _okn_norm(s): return re.sub(r"[\s׳״'\"]", "", s).replace("י", "")
def okn_find_writer(doc, name):
    for i, pg in enumerate(doc):
        for b in pg.get_text("dict")["blocks"]:
            for l in b.get("lines", []):
                t = "".join(s["text"] for s in l["spans"]).strip()
                sz = max(s["size"] for s in l["spans"])
                if 20 < sz < 30 and l["bbox"][1] < 130 and _okn_norm(name) in _okn_norm(t) and len(t) < len(name) + 12:
                    return i, l["bbox"]
    return None, None
def okn_is_tag(l):
    t = "".join(s["text"] for s in l["spans"]).strip()
    return l["bbox"][1] < 130 and any(20 < s["size"] < 30 and s["color"] == 0xffffff for s in l["spans"]) and 2 < len(t) < 30
def okn_line_text(l, words):
    st = "".join(s["text"] for s in l["spans"])
    # 01/01 (פילבר): מילה באנגלית הפכה את סדר הקטעים - "הפוליטי שלנו:DNAכמעט מובנה ב־" → "כמעט מובנה ב־DNA הפוליטי שלנו:" (הסימן: דבוקה משני הצדדים)
    m = re.fullmatch(r"\s*([^A-Za-z]*[^A-Za-z\s־-])([A-Za-z]+)([א-ת][^A-Za-z]*?)\s*", st)
    if m:
        st = m[3] + ("" if m[3].endswith(("־", "-")) else " ") + m[2] + " " + m[1]
    if not re.search(r"\d|(^|\s)[-–](\s|$)|^\s*[.,:;!?]", st):  # בלי מספרים - טקסט הקטע עצמו (סדר לוגי נכון, גרשיים במקום)
        return st
    x0, y0, x1, y1 = l["bbox"]
    ws = [w for w in words if x0 - 1 <= (w[0] + w[2]) / 2 <= x1 + 1 and y0 - 1 <= (w[1] + w[3]) / 2 <= y1 + 1]
    if not ws:
        return "".join(s["text"] for s in l["spans"])
    toks = [w[4] for w in sorted(ws, key=lambda w: -w[2])]  # עברית: מימין לשמאל לפי מיקום (מספרים נשארים שלמים)
    out = ""
    for t in toks:
        if out and (re.fullmatch(r"[,.:;!?)\]]+", t) or (t in ("'", "׳") and re.search(r"(^|\s)\S{1,2}$", out))):
            out += t
        elif out.endswith(("(", "[")):
            out += t
        else:
            out = (out + " " + t) if out else t
    out = re.sub(r'(^|\s)"\s(?=\S)', r'\1"', out) if out.count(' " ') % 2 == 0 else out
    return out
def okn_extract(doc, name):
    pi, tb = okn_find_writer(doc, name)
    if pi is None: return None
    pg = doc[pi]; W = pg.rect.width
    halves = [(0, W)] if W < 1000 else [(W/2, W), (0, W/2)]
    tag_half = 0 if (tb[0] + tb[2]) / 2 > W/2 or W < 1000 else 1
    lines = [l for b in pg.get_text("dict")["blocks"] for l in b.get("lines", [])]
    words = pg.get_text("words")
    hx0, hx1 = halves[tag_half]
    title = " ".join(okn_line_text(l, words).strip() for l in sorted([l for l in lines if hx0 - 2 <= (l["bbox"][0] + l["bbox"][2]) / 2 <= hx1 + 2 or W >= 1000 and len(halves) == 2 and False], key=lambda l: (l["bbox"][1], -l["bbox"][2]))
                     if max(s["size"] for s in l["spans"]) > 40)
    sub = " ".join(okn_line_text(l, words).strip() for l in lines
                   if hx0 - 2 <= (l["bbox"][0] + l["bbox"][2]) / 2 <= hx1 + 2 and any(abs(s["size"]-18) < 1.5 and "FrankRe" in s["font"] and s["color"] == 0 for s in l["spans"]))
    out_lines = []
    order = [tag_half] + [h for h in range(len(halves)) if h != tag_half]
    for hi in order:
        x0, x1 = halves[hi]
        hl = [l for l in lines if x0 - 2 <= (l["bbox"][0]+l["bbox"][2])/2 <= x1 + 2]
        if hi != tag_half:
            if any(okn_is_tag(l) for l in hl): continue
            nb = sum(len(s["text"]) for l in hl for s in l["spans"] if OKN_BODY in s["font"])
            if nb < 800: continue
        for l in hl:
            fonts = [s for s in l["spans"] if s["text"].strip()]
            if not fonts: continue
            body = sum(len(s["text"]) for s in fonts if OKN_BODY in s["font"] and 10 <= s["size"] <= 12)
            bold = sum(len(s["text"]) for s in fonts if "South-Bold" in s["font"] and 11 <= s["size"] <= 13)
            head = all(s["font"] in ("South",) and 18 <= s["size"] <= 22 for s in fonts)
            if body + bold >= 0.5 * sum(len(s["text"]) for s in fonts) and body > 0 or head or (bold and not body):
                out_lines.append((hi, l, "h" if head else ("b" if bold and not body else "p")))
    # columns per half: cluster by right edge
    res = []
    for hi in order:
        L = [(l, k) for h, l, k in out_lines if h == hi]
        if not L: continue
        rights = sorted({round(l["bbox"][2]) for l, k in L if k == "p"}, reverse=True)
        cols = []
        for r in rights:
            if not cols or cols[-1][-1] - r > 30: cols.append([r])
            else: cols[-1].append(r)
        cr = [max(c) for c in cols]
        # 01/01 (ינון מגל): טקסט שעוטף תמונה - מילים בודדות באותה שורה נראו כמו "טור" נפרד. טור אמיתי רחוק מקודמו לפחות ברוחב טור
        pw = sorted(l["bbox"][2] - l["bbox"][0] for l, k in L if k == "p")
        cw = pw[int(len(pw) * 0.75)] if pw else 0
        keep = []
        for c in cols:
            n = sum(1 for l, k in L if k == "p" and min(c) - 1 <= l["bbox"][2] <= max(c) + 1)
            if keep and n <= 3 and keep[-1] - max(c) < 0.9 * cw:
                continue
            keep.append(max(c))
        cr = keep or cr
        def colof(l):
            x = l["bbox"][2]
            return min(range(len(cr)), key=lambda i: abs(cr[i] - x) if x <= cr[i] + 8 else 1e9)
        for ci in range(len(cr)):
            CL = sorted([(l, k) for l, k in L if colof(l) == ci], key=lambda t: t[0]["bbox"][1])
            left = min((l["bbox"][0] for l, k in CL if k == "p"), default=0)
            groups = []
            for l, k in CL:  # קטעים באותו גובה = שורה אחת (למשל פתיח מודגש של סעיף)
                if groups and abs(groups[-1][0][0]["bbox"][1] - l["bbox"][1]) < 2.5 and k != "h" and groups[-1][0][1] != "h":
                    groups[-1].append((l, k))
                else:
                    groups.append([(l, k)])
            for g in groups:
                g.sort(key=lambda t: -t[0]["bbox"][2])
                t = " ".join(okn_line_text(l, words).strip() for l, k in g)
                bb = (min(l["bbox"][0] for l, k in g), min(l["bbox"][1] for l, k in g), max(l["bbox"][2] for l, k in g), max(l["bbox"][3] for l, k in g))
                res.append((g[0][1] if len(g) == 1 else "p", t, bb, cr[ci], left))
    return {"page": pi, "title": title, "sub": sub, "lines": res}
def okn_paragraphs(ex):
    paras, cur, prev = [], "", None
    for k, t, bb, right, left in ex["lines"]:
        t = " ".join(t.split())
        t = re.sub(r"(\d[\d\-–]*)\(\)", r"(\1)", t)  # "1951-2005()" → "(1951-2005)"
        if k == "h":
            if cur: paras.append(cur); cur = ""
            paras.append("§§" + t); prev = None; continue
        ind = right - bb[2]
        if cur and prev:
            ended = bool(re.search(r"[.!?:\"”״׳'…]$", cur))
            short = prev[0] - prev[2] > 12  # השורה הקודמת לא הגיעה לקצה הטור
            same_edge = prev[1] == left and abs(prev[0] - bb[0]) < 8  # אותו קצה שמאלי = עטיפה סביב תמונה, לא סוף פסקה
            if 6 < ind <= 16:
                new = ended or short  # הזחת פסקה רגילה
            else:  # בלי הזחה, או הזחה גדולה (עטיפה סביב תמונה מימין)
                new = ended and short and not same_edge
            if new: paras.append(cur); cur = ""
        if cur.endswith("־") or cur.endswith("-"): cur += t
        else: cur = (cur + " " + t).strip()
        prev = (bb[0], left, left)
    if cur: paras.append(cur)
    return paras


_rejected = []  # מה שנמצא בחלון אבל לא נכתב לסוף השבוע (ללוג ולמייל)
INTERVIEW = re.compile(r"ב?רי?איון|מתראיי?ן|שיחה עם")


def weekend_ok(src: str, a: dict, fri: date | None) -> bool:
    """רק מה שנכתב לסוף השבוע (12/12): ישראל היום = המגזין ("השבוע"); מעריב / מקור ראשון / ידיעות = עיתון יום שישי
    (מה שעלה ביום חמישי הוא טור של העיתון היומי). בשבע ועולם קטן הם שבועונים - הכול נחשב."""
    if src == "ih":
        return "/magazine/" in a.get("url", "")
    if src in ("maariv", "mr", "ynet") and fri:
        d = parse_date(a.get("date", ""))
        return not d or d.date() == fri
    return True


def main_pick(arts: list) -> dict:
    """הטור העיקרי של הכותב בסוף השבוע: קודם טור (לא ריאיון / ידיעה קצרה), ואז הארוך."""
    def words(a): return sum(len(p.split()) for p in a["paras"])
    def solo(a): return not re.search(r"\S\s*(,|\||/| ו-)\s*\S", a.get("author", "") or "")  # 25/12 (ליבסקינד): כתבה משותפת עם עוד כותב = לא הטור
    def is_col(a): return solo(a) and not INTERVIEW.search((a.get("title", "") + " " + a.get("sub", ""))[:400]) and words(a) >= 400
    return max(arts, key=lambda a: (is_col(a), words(a)))


def find_columns(name: str, sources: list, since: datetime, until: datetime | None = None) -> list:
    """כל הטורים של הכותב מאז תחילת החלון (החדש ראשון) - רק כאלה שנכתבו לסוף השבוע."""
    found = []
    fri = until.date() if until else None
    for src, arg in sources:
        if src == "okn":
            a = okn_find(name, since)
            if a:
                found.append(a)
            continue
        if src == "ynet":
            for a in ynet_items(since):
                d = parse_date(a["date"])
                if name_match(name, a) and (not d or (d >= since and (not until or d <= until))):
                    if weekend_ok(src, a, fri):
                        found.append(a)
                    else:
                        _rejected.append((name, a))
            continue
        cands = [(u, False) for u in haaretz_links(name)] if src == "haaretz" else links_for(src, arg)
        seen, old_streak = set(), 0
        for u, il in cands:
            u = u.split("?")[0].split("#")[0]
            if u in seen:
                continue
            seen.add(u)
            if len(seen) > 10 or old_streak >= 3:
                break
            a = get_article(u, il=il)
            if a.get("err") or not name_match(name, a):
                continue
            d = parse_date(a["date"])
            if d and d < since:
                old_streak += 1
                continue
            if d and until and d > until:
                continue
            a.pop("page_has", None)
            if not weekend_ok(src, a, fri):
                _rejected.append((name, a))
                continue
            found.append(a)
        if found:
            break
    uniq, urls = [], set()
    for a in sorted(found, key=lambda a: a.get("date", ""), reverse=True):
        if a["url"] not in urls:
            urls.add(a["url"])
            uniq.append(a)
    return uniq


def status_of(a: dict) -> int:
    """1 = מוכן, 2 = בתשלום / לא נגיש."""
    words = sum(len(p.split()) for p in a.get("paras", []))
    return 1 if a.get("free", True) and words >= 150 else 2


# ---------- תאריכים ----------
def week_friday(now: datetime) -> date:
    d = now.date()
    return d + timedelta(days=(4 - d.weekday()) % 7)  # יום שישי הקרוב (או היום)


PARSHIOT = {"BERESHIS": "בראשית", "NOACH": "נח", "LECH_LECHA": "לך לך", "VAYERA": "וירא", "CHAYEI_SARA": "חיי שרה",
            "TOLDOS": "תולדות", "VAYETZEI": "ויצא", "VAYISHLACH": "וישלח", "VAYESHEV": "וישב", "MIKETZ": "מקץ",
            "VAYIGASH": "ויגש", "VAYECHI": "ויחי", "SHEMOS": "שמות", "VAERA": "וארא", "BO": "בא", "BESHALACH": "בשלח",
            "YISRO": "יתרו", "MISHPATIM": "משפטים", "TERUMAH": "תרומה", "TETZAVEH": "תצוה", "KI_SISA": "כי תשא",
            "VAYAKHEL": "ויקהל", "PEKUDEI": "פקודי", "VAYIKRA": "ויקרא", "TZAV": "צו", "SHMINI": "שמיני", "TAZRIA": "תזריע",
            "METZORA": "מצורע", "ACHREI_MOS": "אחרי מות", "KEDOSHIM": "קדושים", "EMOR": "אמור", "BEHAR": "בהר",
            "BECHUKOSAI": "בחוקותי", "BAMIDBAR": "במדבר", "NASSO": "נשא", "BEHAALOSCHA": "בהעלותך", "SHLACH": "שלח",
            "KORACH": "קרח", "CHUKAS": "חקת", "BALAK": "בלק", "PINCHAS": "פינחס", "MATOS": "מטות", "MASEI": "מסעי",
            "DEVARIM": "דברים", "VAESCHANAN": "ואתחנן", "EIKEV": "עקב", "REEH": "ראה", "SHOFTIM": "שופטים",
            "KI_SEITZEI": "כי תצא", "KI_SAVO": "כי תבוא", "NITZAVIM": "נצבים", "VAYEILECH": "וילך", "HAAZINU": "האזינו",
            "VZOS_HABERACHA": "וזאת הברכה"}
HEB_MONTHS = {1: "ניסן", 2: "אייר", 3: "סיון", 4: "תמוז", 5: "אב", 6: "אלול", 7: "תשרי", 8: "חשון", 9: "כסלו",
              10: "טבת", 11: "שבט", 12: "אדר", 13: "אדר ב'"}


def heb_num(n: int) -> str:
    vals = [(400, "ת"), (300, "ש"), (200, "ר"), (100, "ק"), (90, "צ"), (80, "פ"), (70, "ע"), (60, "ס"), (50, "נ"),
            (40, "מ"), (30, "ל"), (20, "כ"), (10, "י"), (9, "ט"), (8, "ח"), (7, "ז"), (6, "ו"), (5, "ה"), (4, "ד"),
            (3, "ג"), (2, "ב"), (1, "א")]
    out = ""
    n = n % 1000
    while n:
        if n in (15, 16):
            out += "ט" + ("ו" if n == 15 else "ז")
            break
        for v, ch in vals:
            if v <= n:
                out += ch
                n -= v
                break
    return out[:-1] + '"' + out[-1] if len(out) > 1 else out + "'"


def parsha_and_date(fri: date) -> tuple[str, str]:
    parsha, hd = "", ""
    try:
        from pyluach import dates, parshios
        sat = dates.GregorianDate(fri.year, fri.month, fri.day) + 1
        parsha = parshios.getparsha_string(sat, israel=True, hebrew=True) or ""
        hf = dates.GregorianDate(fri.year, fri.month, fri.day).to_heb()
        hd = "ערב שבת קודש, " + hf.hebrew_date_string()
    except Exception as e:  # noqa: BLE001
        print("pyluach:", type(e).__name__, e, flush=True)
    print(f"PARSHA {parsha} | {hd}", flush=True)
    return parsha, hd


# ---------- מצב ----------
def load_state() -> dict:
    try:
        return json.load(open(STATE))
    except Exception:  # noqa: BLE001
        return {}


def save_state(s: dict) -> None:
    weeks = s.setdefault("weeks", {})
    for k in sorted(weeks)[:-6]:
        weeks.pop(k)
    json.dump(s, open(STATE, "w"), ensure_ascii=False, indent=1)


def sign(vid: str, kind: str) -> str:
    return hmac.new(SECRET.encode(), f"{vid}|{kind}".encode(), hashlib.sha256).hexdigest()[:20]


# ---------- מייל ----------
COLUMNS_LABEL = os.environ.get("COLUMNS_LABEL", "סוכנים/טורים לשבת")


def _mutf7(s: str) -> str:
    """שם תווית בקידוד של IMAP (modified UTF-7) - לשמות בעברית."""
    out, buf = [], ""

    def flush():
        nonlocal buf
        if buf:
            out.append("&" + base64.b64encode(buf.encode("utf-16-be")).decode().rstrip("=").replace("/", ",") + "-")
            buf = ""
    for ch in s:
        if 0x20 <= ord(ch) <= 0x7E:
            flush()
            out.append("&-" if ch == "&" else ch)
        else:
            buf += ch
    flush()
    return "".join(out)


def file_mail(msgid: str, keep_inbox: bool = False) -> None:
    """מסנני Gmail לא חלים על מייל ששלחת לעצמך - לכן הסוכן עצמו מתייג (סוכנים/טורים לשבת) ומוציא מהדואר הנכנס, דרך IMAP."""
    import imaplib
    try:
        M = imaplib.IMAP4_SSL("imap.gmail.com")
        M.login(GMAIL_USER, GMAIL_PASS)
        M.select("INBOX")
        uids = []
        for _ in range(12):
            typ, data = M.uid("SEARCH", "X-GM-RAW", '"rfc822msgid:' + msgid.strip("<>") + '"')
            uids = data[0].split() if typ == "OK" and data and data[0] else []
            if uids:
                break
            time.sleep(3)
        if not uids:
            print("::warning title=label::message not found in INBOX", flush=True)
            M.logout()
            return
        lab = '"' + _mutf7(COLUMNS_LABEL) + '"'
        for u in uids:
            if keep_inbox:
                print("  label:", M.uid("STORE", u, "+X-GM-LABELS", f"({lab})"), flush=True)
            else:  # MOVE מהדואר הנכנס לתווית = מוסיף תווית ומוריד מהדואר הנכנס
                r = M.uid("MOVE", u, lab)
                print("  move:", r, flush=True)
                if r[0] != "OK":
                    M.uid("STORE", u, "+X-GM-LABELS", f"({lab})")
                    M.uid("STORE", u, "+FLAGS", "(\\Deleted)")
                    M.expunge()
        M.logout()
        print(f"filed: {COLUMNS_LABEL}" + (" (+inbox)" if keep_inbox else ""), flush=True)
    except Exception as e:  # noqa: BLE001  התיוג לא עוצר כלום
        print(f"::warning title=label::{type(e).__name__}: {e}", flush=True)


def send_mail(subject: str, body_html: str, attachment: str | None = None, to: str | None = None,
              bcc: list | None = None, keep_inbox: bool = False, label: bool = True, only_bcc: bool = False) -> None:
    """attachment = נתיב אחד או רשימת נתיבים. only_bcc = נמסר רק לנמעני העותק הנסתר (אריה מקבל אישור נפרד ולא עותק שני)."""
    msg = EmailMessage()
    msg["Message-ID"] = make_msgid(domain="gmail.com")
    msg["From"] = f"טורי סוף השבוע <{GMAIL_USER}>"
    msg["To"] = to or GMAIL_USER
    msg["Subject"] = subject
    if bcc:
        msg["Bcc"] = ", ".join(bcc)  # send_message שולח גם לנמעני Bcc ומוחק את הכותרת לפני השליחה
    msg.set_content("המייל הזה מוצג כ-HTML.")
    msg.add_alternative(f'<div dir="rtl" style="font-family:Arial,sans-serif;font-size:15px;line-height:1.6">{body_html}</div>',
                        subtype="html")
    for att in ([attachment] if isinstance(attachment, str) else (attachment or [])):
        with open(att, "rb") as f:
            msg.add_attachment(f.read(), maintype="application", subtype="pdf", filename=os.path.basename(att))
    with smtplib.SMTP_SSL("smtp.gmail.com", 465) as s:
        s.login(GMAIL_USER, GMAIL_PASS)
        s.send_message(msg, to_addrs=bcc if only_bcc and bcc else None)
    print("mail sent:", subject, "| to #", RECIPIENTS.index(to) if to in RECIPIENTS else 0,
          f"| bcc {len(bcc)}" if bcc else "", flush=True)
    if label and COLUMNS_LABEL and (to or GMAIL_USER).lower() == GMAIL_USER.lower():
        file_mail(msg["Message-ID"], keep_inbox)


def selection_mail(week: str, wk: dict, only_me: bool = False) -> None:
    for r, to in enumerate(RECIPIENTS[:1] if only_me else RECIPIENTS):  # לכל נמען קישור משלו; המספר שלו חתום בתוך w (בלי שינוי ב-Make)
        try:
            _selection_mail(f"{week}~{r}" if r else week, wk, to)
        except Exception as e:  # noqa: BLE001  נמען נוסף שנכשל לא יעצור את השאר
            print(f"::warning title=selection mail #{r}::{type(e).__name__}: {e}", flush=True)
            if r == 0:
                raise


def _selection_mail(w: str, wk: dict, to: str) -> None:
    week = w.split("~")[0]
    items = sorted(wk["items"], key=lambda it: (PAPER_ORDER.index(it["paper"]) if it["paper"] in PAPER_ORDER else 99))
    payload = {"w": w, "s": sign(w, "cols"), "t": wk.get("title", ""),
               "it": [[it["id"], it["writer"], it["paper"], it.get("title", ""), it["status"], 1 if it.get("default") else 0]
                      for it in items]}
    d = base64.urlsafe_b64encode(json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode()).decode().rstrip("=")
    link = f"{CLICK_URL}?k=colsel&id={quote(week)}&d={d}"
    rows = []
    by = {}
    for it in items:
        by.setdefault(it["paper"], []).append(it)
    for paper in sorted(by, key=lambda p: PAPER_ORDER.index(p) if p in PAPER_ORDER else 99):
        rows.append(f'<tr><td colspan="2" style="padding:10px 0 2px;font-weight:bold;color:#7a5c2e;border-bottom:1px solid #d8c7a5">{html.escape(paper)}</td></tr>')
        for it in by[paper]:
            mark = {0: "⏳ עוד לא עלה", 1: "✅", 2: "🔒 בתשלום"}[it["status"]]
            t = html.escape(it.get("title") or "")
            rows.append(f'<tr><td style="padding:3px 0 3px 10px;white-space:nowrap">{html.escape(it["writer"])}</td>'
                        f'<td style="padding:3px 0">{mark} {t}</td></tr>')
    ready = sum(1 for it in items if it["status"] == 1)
    btn = ('display:inline-block;padding:12px 26px;border-radius:24px;background:#1a56b0;color:#fff;'
           'font-weight:bold;font-size:17px;text-decoration:none')
    body = (f'<h2 style="margin:0 0 4px">📰 טורי סוף השבוע {html.escape(wk.get("title", ""))}</h2>'
            f'<p style="margin:0 0 12px">עלו {ready} טורים. לחצו על הכפתור, סמנו ✔ את מה שרוצים ובחרו A4 או חוברת A5 - '
            f'הקובץ יגיע במייל תוך כמה דקות.</p>'
            f'<p><a href="{html.escape(link)}" style="{btn}">✔ לבחירת הטורים</a></p>'
            f'<table style="border-collapse:collapse;font-size:14px">{"".join(rows)}</table>'
            + (f'<p style="color:#8a7a62;font-size:13px">לא עלו השבוע (או בתשלום): {html.escape(", ".join(wk.get("missing", [])))}</p>'
               if wk.get("missing") else "")
            + '<p style="color:#8a7a62;font-size:13px">(בתוך מייל אי אפשר לסמן תיבות - לכן הבחירה נפתחת בדף קטן.)</p>')
    send_mail(f"📰 טורי סוף השבוע {wk.get('title', '')} - לבחירה", body, to=to, keep_inbox=True)  # צריך פעולה - נשאר גם בדואר הנכנס


# ---------- סריקה ----------
def do_scan(arg: str) -> None:
    now = datetime.now(IL_TZ)
    dry = arg.startswith("dry")
    test = arg.startswith("test") or dry
    fri = date.fromisoformat(arg.split(":", 1)[1]) if ":" in arg else week_friday(now)
    week = fri.isoformat()
    # רק טורי סוף השבוע: מה שעלה מחמישי (בשבע / המוסף יוצאים בחמישי) עד שישי לפני שבת
    since = datetime.combine(fri - timedelta(days=1), datetime.min.time(), IL_TZ)
    until = datetime.combine(fri, datetime.min.time(), IL_TZ).replace(hour=16)
    state = load_state()
    wk = state.setdefault("weeks", {}).setdefault(week, {})
    if wk.get("sent") and not test:
        print(f"::notice title=SCAN::week {week} already sent", flush=True)
        return
    parsha, hdate = parsha_and_date(fri)
    wk["title"] = f"פרשת {parsha}" if parsha else ""
    wk["hdate"] = hdate
    items, missing, paid = [], [], []
    for name, paper, sources in WRITERS:
        try:
            arts = find_columns(name, sources, since - timedelta(hours=36) if name in EARLY else since, until)
        except Exception as e:  # noqa: BLE001
            print(f"::warning title=WRITER {name}::{type(e).__name__}: {e}", flush=True)
            arts = []
        if any(status_of(a) == 1 for a in arts):
            wk.setdefault("found", {})[name] = main_pick([a for a in arts if status_of(a) == 1])["url"]
        elif not arts and wk.get("found", {}).get(name):  # 25/12: נמצא בסריקה קודמת הבוקר ונעלם עכשיו - משתמשים במה שנמצא
            try:
                a = get_article(wk["found"][name], il=any(x[0] in NEEDS_IL for x in sources))
                arts = [a] if a.get("paras") and status_of(a) == 1 else []
                print(f"::notice title=KEEP {name}::{len(arts)} from an earlier scan", flush=True)
            except Exception as e:  # noqa: BLE001
                print(f"::warning title=KEEP {name}::{type(e).__name__}: {e}", flush=True)
        if not arts:
            missing.append(name)
        free_arts = [a for a in arts if status_of(a) == 1]
        if arts and not free_arts:
            paid.append(name)
        if free_arts:  # הטור העיקרי של השבוע = טור (לא ריאיון), הארוך מבין הפתוחים
            a = main_pick(free_arts)
            items.append({"writer": name, "paper": paper, "url": a["url"], "title": a["title"], "sub": a["sub"][:300],
                          "date": a["date"], "status": 1, "default": 1, "words": sum(len(p.split()) for p in a["paras"])})
        info = "; ".join(f"{a['date'][5:16]} {a['title'][:50]} ({'free' if status_of(a) == 1 else 'PAY'}, {sum(len(p.split()) for p in a['paras'])}w)" for a in arts[:3])
        rej = "; ".join(f"{b['date'][5:16]} {b['title'][:40]}" for n, b in _rejected if n == name)
        print(f"::notice title={name}::{info or 'לא נמצא'}" + (f" || לא סופ\"ש: {rej}" if rej else ""), flush=True)
    for i, it in enumerate(items):
        it["id"] = f"i{i}"
    wk["items"] = items
    wk["missing"] = missing + paid
    wk.setdefault("checks", []).append(f"{now:%a %H:%M} missing={len(missing)}")
    hour = "test" if test else arg.split(":")[0]
    # שבוע "מוקדם" (columns_rush.txt מכיל את תאריך שישי): כבר הסריקה של 7:00 שולחת עם מה שיש
    try:
        rush = week in open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "columns_rush.txt"), encoding="utf-8").read()
    except OSError:
        rush = False
    if rush and hour == "7":
        print(f"::notice title=SCAN 7::rush week {week} - sending now with what exists", flush=True)
    if missing and hour not in ("10", "test", "force") and not (rush and hour == "7"):
        print(f"::notice title=SCAN {hour}::missing {len(missing)}: {', '.join(missing)} - waiting", flush=True)
        save_state(state)
        return
    if dry:
        print("::notice title=DRY::" + json.dumps([[i["id"], i["writer"], i.get("title", "")[:40], i["status"]] for i in items], ensure_ascii=False)[:3800], flush=True)
    else:
        selection_mail(week, wk, only_me=arg.startswith("testme"))  # testme:DATE = מייל בחירה מחודש רק לאריה
    wk["sent"] = bool(wk.get("sent")) or not test
    save_state(state)
    if not dry and not test:
        send_subs(week)


def send_subs(week: str, late: bool = False) -> None:
    """מנויים קבועים: לכל מנוי שעוד לא קיבל השבוע - חוברת רק עם הכותבים שלו. late = לחפש שוב כותבים שלא עלו בסריקה."""
    for addr, writers, fmt, toc_on in SUBS:
        state = load_state()
        wk = state.get("weeks", {}).get(week) or {}
        if addr in wk.get("subs_sent", []) or not wk.get("items"):
            continue
        have = {it["writer"]: it for it in wk["items"] if it.get("status") == 1}
        if late:
            fri = date.fromisoformat(week)
            since = datetime.combine(fri - timedelta(days=1), datetime.min.time(), IL_TZ)
            until = datetime.combine(fri, datetime.min.time(), IL_TZ).replace(hour=16)
            nxt = max([int(it["id"][1:]) for it in wk["items"] if it["id"][1:].isdigit()] + [-1]) + 1
            for name, paper, sources in WRITERS:
                if name not in writers or name in have:
                    continue
                try:
                    found = [a for a in find_columns(name, sources, since - timedelta(hours=36) if name in EARLY else since, until)
                             if status_of(a) == 1]
                except Exception as e:  # noqa: BLE001
                    print(f"::warning title=SUB LATE {name}::{type(e).__name__}: {e}", flush=True)
                    continue
                if found:
                    a = main_pick(found)
                    it = {"writer": name, "paper": paper, "url": a["url"], "title": a["title"], "sub": a["sub"][:300], "date": a["date"],
                          "status": 1, "default": 1, "words": sum(len(p.split()) for p in a["paras"]), "id": f"i{nxt}", "late": 1}
                    nxt += 1
                    wk["items"].append(it)
                    wk["missing"] = [m for m in wk.get("missing", []) if m != name]
                    have[name] = it
            save_state(state)
        ids = [have[n]["id"] for n in writers if n in have]
        if not ids:
            print(f"::notice title=SUB::{week} none of {writers} yet - will retry", flush=True)
            continue
        print(f"::notice title=SUB::{week} {fmt} {len(ids)} cols -> subscriber", flush=True)
        try:
            do_build(f"{week}|{','.join(ids)}|{fmt}" + ("" if toc_on else "|X"), auto=True, note=SUB_NOTE, to_addr=addr)
        except Exception as e:  # noqa: BLE001  מנוי שנכשל לא עוצר את השאר
            print(f"::warning title=SUB::{type(e).__name__}: {e}", flush=True)


# ---------- בנייה ----------
def esc(s: str) -> str:
    return html.escape(s or "")


def fmt_date(iso: str) -> str:
    d = parse_date(iso)
    return f"{d:%d.%m.%Y}" if d else ""


CSS_COMMON = """
@font-face { font-family: Body; src: local("Frank Ruehl CLM"), local("FrankRuehlCLM-Medium"), local("Noto Serif Hebrew"), local("DejaVu Serif"); }
html { direction: rtl; }
body { font-family: "Frank Ruehl CLM", "Noto Serif Hebrew", "DejaVu Serif", serif; color: #111; margin: 0; }
h1, h2, .kicker, .byline, .toc, .cover, .runner { font-family: "Yehuda CLM", "David CLM", "Miriam CLM", "Noto Sans Hebrew", "DejaVu Sans", sans-serif; }
.cover { page: cover; text-align: center; break-after: page; }
.cover .frame { border: 3pt double #333; padding: 14mm 8mm; }
.cover .top { font-size: 11pt; letter-spacing: 2pt; color: #555; }
.cover h1 { font-size: 30pt; margin: 6mm 0 2mm; line-height: 1.15; }
.cover .parsha { font-size: 20pt; margin: 0 0 3mm; }
.cover .dates { font-size: 11pt; color: #444; }
.toc { margin-top: 9mm; text-align: right; font-size: 10.5pt; }
.toc .paper { font-weight: bold; margin: 3mm 0 1mm; border-bottom: 0.6pt solid #999; color: #333; }
.toc a { color: #111; text-decoration: none; display: block; margin: 0.8mm 0; }
.toc a::after { content: leader('.') target-counter(attr(href), page); }
.toc .w { font-weight: bold; }
article { break-before: page; }
.kicker { font-size: 9pt; color: #666; letter-spacing: 1pt; border-bottom: 0.6pt solid #999; padding-bottom: 1mm; margin-bottom: 2mm; }
h2 { font-size: 19pt; line-height: 1.15; margin: 0 0 2mm; }
.sub { font-size: 11pt; color: #333; margin: 0 0 2mm; font-weight: bold; }
.byline { font-size: 10pt; margin-bottom: 3mm; }
.byline b { font-size: 11pt; }
.hdr { break-inside: avoid; page-break-inside: avoid; break-after: avoid; page-break-after: avoid; }
.body p:first-child { break-before: avoid; }
.body h4.mid { font-family: "Yehuda CLM", "David CLM", "Noto Sans Hebrew", sans-serif; font-size: 10.5pt; font-weight: bold; margin: 2.2mm 0 0.8mm; break-after: avoid; page-break-after: avoid; }
.body p { margin: 0 0 1.2mm; text-indent: 0; text-align: justify; hyphens: none; orphans: 2; widows: 2; }

.body p:first-child { font-weight: bold; }
.end { text-align: center; margin-top: 2mm; color: #777; }
.back { page: cover; break-before: page; text-align: center; padding-top: 70mm; font-size: 24pt; font-family: "Yehuda CLM", "David CLM", sans-serif; }
.blank { break-before: page; }
"""

CSS_A5 = """
@page { size: A5; margin: 13mm 12mm 14mm 12mm;
  @bottom-center { content: counter(page); font-size: 8.5pt; font-family: "David CLM", sans-serif; }
  @top-center { content: "TITLE"; font-size: 7.5pt; color: #777; font-family: "David CLM", sans-serif; } }
@page cover { @bottom-center { content: none; } @top-center { content: none; } }
body { font-size: 10.2pt; line-height: 1.42; }
h2 { font-size: 15pt; }
.cover { padding-top: 0; }
.cover .frame { padding: 7mm 5mm; }
.cover h1 { font-size: 24pt; margin: 3mm 0 1mm; }
.cover .parsha { font-size: 16pt; }
.toc { margin-top: 5mm; font-size: 8.6pt; }
.toc .paper { margin: 1.6mm 0 0.5mm; }
.toc a { margin: 0.3mm 0; }
article { break-before: auto; margin-top: 6mm; border-top: 1pt solid #333; padding-top: 2.5mm; }
.cover + article { border-top: none; margin-top: 0; }
"""

CSS_A4 = """
@page { size: A4; margin: 15mm 14mm 16mm 14mm;
  @bottom-center { content: counter(page); font-size: 9pt; font-family: "David CLM", sans-serif; }
  @top-center { content: "TITLE"; font-size: 8pt; color: #777; font-family: "David CLM", sans-serif; } }
@page cover { @bottom-center { content: none; } @top-center { content: none; } }
body { font-size: 10.4pt; line-height: 1.4; }
article { break-before: auto; margin-top: 7mm; border-top: 1.2pt solid #333; padding-top: 3mm; }
.cover + article { border-top: none; margin-top: 0; }
.body { column-count: 2; column-gap: 7mm; column-rule: 0.4pt solid #bbb; }
.cover { padding-top: 20mm; }
"""


# 02/01/2027: סימן מים - הסמל של AryeBuilds (אריה + A), אפור בהיר מאחורי הטקסט, בכל עמוד חוץ מהכריכה (@page cover).
# צבע אטום ולא שקיפות, כדי שיודפס אותו דבר בכל מדפסת. WATERMARK = "" מבטל.
WATERMARK = os.environ.get("COLUMNS_WATERMARK", "#ebebeb")
WM_PATH = ("M537 153H717L1191 1101H906L845 969H748L627 1078 506 969H409L348 1101H63Z M464 453L559 433 627 512 695 433 790 453 "
           "718 506 799 693 736 779 736 850 703 886 640 850 640 819 689 771 689 765H565V771L614 819V850L551 886 518 850 518 779 "
           "455 693 536 506Z M419 537H497L377 721 497 916H413L287 722Z M835 537H757L877 721 757 916H841L967 722Z "
           "M553 915L627 875 701 915 627 1056Z")
WM_EYES = ("M492 634H551Q583 634 583 669V703Q571 677 552 677Q519 679 507 647Z "
           "M762 634H703Q671 634 671 669V703Q683 677 702 677Q735 679 747 647Z")


def watermark_css(fmt: str) -> str:
    if not WATERMARK:
        return ""
    import base64
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="63 153 1128 948" width="1128" height="948"><g fill="{WATERMARK}">'
           f'<path fill-rule="evenodd" d="{WM_PATH}"/><path d="{WM_EYES}"/></g></svg>')
    uri = "data:image/svg+xml;base64," + base64.b64encode(svg.encode()).decode()
    size = "78mm" if fmt == "A5" else "115mm"
    return (f'\n@page {{ background: url("{uri}") no-repeat center; background-size: {size} auto; }}\n'
            "@page cover { background: none; }\n")


# 12/12: תוכן העניינים חייב להיכנס בעמוד השער. אם לא נכנס - מקטינים בהדרגה (גופן, רווחים, קיצור כותרות ארוכות)
TOC_LEVELS = [  # (גודל גופן בתוכן, מקסימום תווים בכותרת, דחיסת השער)
    (None, 0, 0), (8.2, 70, 0), (7.8, 58, 1), (7.4, 48, 1), (7.0, 40, 2), (6.6, 34, 2), (6.2, 28, 2)]


def _short(t: str, n: int) -> str:
    if not n or len(t) <= n:
        return t
    cut = t[:n].rsplit(" ", 1)[0]
    return cut.rstrip(" -–:,") + "…"


def build_html(arts: list, fmt: str, title: str, hdate: str, fri: date, pad: int = 0, lvl: int = 0,
               cover_only: bool = False, toc_on: bool = True) -> str:
    head_title = f"טורי סוף השבוע · {title}" if title else "טורי סוף השבוע"
    css = CSS_COMMON + (CSS_A5 if fmt == "A5" else CSS_A4).replace("TITLE", head_title.replace('"', "")) + watermark_css(fmt)
    fs, maxc, dense = TOC_LEVELS[min(lvl, len(TOC_LEVELS) - 1)]
    if fs:
        css += f".toc {{ font-size: {fs}pt; line-height: 1.25; }} .toc a {{ margin: 0.1mm 0; }} .toc .paper {{ margin: 1mm 0 0.3mm; }}"
    if dense >= 1:
        css += ".cover .frame { padding: 4mm 4mm; } .cover h1 { font-size: 20pt; margin: 1mm 0 0; } .cover .parsha { font-size: 13pt; margin: 0 0 1mm; } .toc { margin-top: 3mm; }"
    if dense >= 2:
        css += ".cover .frame { padding: 3mm 3mm; border-width: 2pt; } .cover .top { font-size: 9pt; } .cover h1 { font-size: 17pt; } .cover .dates { font-size: 9pt; } .toc { margin-top: 2mm; }"
    toc, by = [], {}
    for a in arts:
        by.setdefault(a["paper"], []).append(a)
    for paper in sorted(by, key=lambda p: PAPER_ORDER.index(p) if p in PAPER_ORDER else 99):
        toc.append(f'<div class="paper">{esc(paper)}</div>')
        for a in by[paper]:
            toc.append(f'<a href="#{a["id"]}"><span class="w">{esc(a["writer"])}</span> – {esc(_short(a["title"], maxc))} </a>')
    cover = (f'<section class="cover"><div class="frame"><div class="top">בס"ד</div>'
             f'<h1>טורי סוף השבוע</h1><div class="parsha">{esc(title)}</div>'
             f'<div class="dates">{esc(hdate)} · {fri:%d.%m.%Y}</div>'
             f'<div class="toc">{"".join(toc)}</div></div></section>')
    if not toc_on:  # 20/12 (מנויים): בלי תוכן עניינים ובלי עמוד שער - כותרת קטנה בראש העמוד הראשון
        cover = (f'<div class="minihead">טורי סוף השבוע · {esc(title)} · {esc(hdate)} · {fri:%d.%m.%Y}</div>')
        css += (".minihead { text-align: center; font-family: 'Yehuda CLM', 'David CLM', sans-serif; font-size: 10pt; color: #555;"
                " border-bottom: 0.8pt solid #999; padding-bottom: 1.5mm; margin-bottom: 3mm; }"
                " .minihead + article { break-before: auto; border-top: none; margin-top: 0; }")
    body = []
    for a in ([] if cover_only else arts):
        paras = "".join(f'<h4 class="mid">{esc(p[2:])}</h4>' if p.startswith("§§") else f"<p>{esc(p)}</p>" for p in a["paras"])
        body.append(f'<article id="{a["id"]}"><div class="hdr"><div class="kicker">{esc(a["paper"])}</div><h2>{esc(a["title"])}</h2>'
                    + (f'<div class="sub">{esc(a["sub"])}</div>' if a.get("sub") else "")
                    + f'<div class="byline"><b>{esc(a["writer"])}</b> · {fmt_date(a.get("date", ""))}</div></div>'
                    f'<div class="body">{paras}</div><div class="end">❖</div></article>')
    blanks = '<div class="blank"></div>' * pad
    back = '<section class="back">שבת שלום ומבורך</section>' if fmt == "A5" and not cover_only else ""
    return f'<!doctype html><html lang="he" dir="rtl"><head><meta charset="utf-8"><style>{css}</style></head><body>{cover}{"".join(body)}{blanks}{back}</body></html>'


def toc_level(arts: list, fmt: str, title: str, hdate: str, fri: date) -> int:
    """הרמה הראשונה שבה השער + תוכן העניינים נכנסים בעמוד אחד."""
    from weasyprint import HTML
    first = arts[0]["id"]
    for i in range(len(TOC_LEVELS)):
        # בדיקה על המסמך המלא (מספרי העמודים בתוכן מאריכים שורות): הטור הראשון חייב להתחיל בעמוד 2
        pages = HTML(string=build_html(arts, fmt, title, hdate, fri, lvl=i)).render().pages
        at = next((k for k, pg in enumerate(pages) if first in pg.anchors), -1)
        print(f"::notice title=TOC {fmt}::level {i}: first column on page {at + 1} ({len(arts)} columns)", flush=True)
        if at <= 1:
            return i
    return len(TOC_LEVELS) - 1


def impose_booklet(src: str, dst: str) -> int:
    """חוברת: עמודי A5 משובצים שניים-שניים על A4 לרוחב, לקיפול באמצע והידוק (סדר עברי - נפתחת מימין)."""
    from pypdf import PdfReader, PdfWriter, PageObject, Transformation
    r = PdfReader(src)
    pages = list(r.pages)
    n = len(pages)
    assert n % 4 == 0, n
    w = float(pages[0].mediabox.width)
    h = float(pages[0].mediabox.height)
    out = PdfWriter()

    def sheet(left, right):
        sp = PageObject.create_blank_page(width=2 * w, height=h)
        sp.merge_transformed_page(pages[left], Transformation().translate(0, 0))
        sp.merge_transformed_page(pages[right], Transformation().translate(w, 0))
        out.add_page(sp)

    for s in range(n // 4):
        sheet(2 * s, n - 1 - 2 * s)          # צד חיצוני: שמאל = עמוד קדמי, ימין = עמוד אחורי
        sheet(n - 2 - 2 * s, 2 * s + 1)      # צד פנימי (הדפסה דו-צדדית, היפוך בצד הקצר)
    with open(dst, "wb") as f:
        out.write(f)
    return n // 4


# ---------- בדיקה ותיקון: השוואה לאתר (קוד) + Gemini (אם יש מפתח) ----------
# כל בנייה עוברת בדיקה לפני השליחה. תיקוני ה-AI מוגבלים לפעולות על הטקסט שכבר קיים או שנמצא באתר
# (מחיקת זבל/כפילות, הפרדת כותרת ביניים, פיצול/איחוד פסקה, השלמת קטע מהאתר) - ה-AI לא כותב ולא מנסח טקסט.
# התוצאה נשמרת במצב (wk.ai) כך שבנייה חוזרת / שליחה לקבוצה יוצאות זהות. כפתור "בדוק ותקן" = בדיקה מחדש בלי זיכרון.
GEMINI_KEY = os.environ.get("GEMINI_API_KEY", "").strip()
# flash-lite: שנייה-שתיים לטור ומכסה חינמית גדולה. flash רק כגיבוי (במסלול החינמי רק 20 בקשות ביום)
GEMINI_MODELS = list(dict.fromkeys(m for m in (os.environ.get("GEMINI_MODEL", "").strip(), "gemini-flash-lite-latest",
                                                "gemini-3.5-flash-lite", "gemini-flash-latest") if m))
_gem_last = 0.0
_gem_start = None
AI_BUDGET = int(os.environ.get("AI_BUDGET", "300"))  # שניות לכל בדיקות ה-AI בהרצה אחת - שהקובץ לא יתעכב


def ref_of(page: str, out_words: int = 0) -> tuple[str, bool, bool]:
    """טקסט הייחוס מהאתר: articleBody (JSON-LD); אם אין - <p> שבתוך <article>, ואם זה קצר מהטור שחולץ
    (בשבע: רוב הגוף לא ב-<p> של <article>) - trafilatura במצב מלא / כל ה-<p> בדף.
    מחזיר (טקסט, יש articleBody, אמין = לא קצר מהטור שחולץ)."""
    ab = ld_article(page).get("articleBody") or ""
    if not ab:
        m = re.search(r'"articleBody"\s*:\s*"((?:[^"\\]|\\.)*)"', page)
        if m:
            try:
                ab = json.loads('"' + m.group(1) + '"')
            except Exception:  # noqa: BLE001
                ab = ""
    ab = html.unescape(re.sub(r"<[^>]+>", "\n", ab))
    ab = re.sub(r"https?://\S+", " ", ab).replace("\u200f", " ").strip()
    need = 0.8 * out_words
    if len(ab) > 400 and len(ab.split()) >= need:
        return ab, True, True

    def ps(blk):
        raw = [re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", "", x))).strip()
               for x in re.findall(r"<p\b[^>]*>(.*?)</p>", blk, re.S)]
        return "\n".join(x for x in raw if len(x) > 50)
    m = re.search(r"<article\b.*?</article>", page, re.S)
    cands = [ps(m.group(0) if m else page)]
    try:
        import trafilatura
        cands.append(trafilatura.extract(page, include_comments=False, include_tables=False, favor_recall=True,
                                         deduplicate=False) or "")
    except Exception:  # noqa: BLE001
        pass
    cands.append(ps(page))
    if len(ab) > 400:
        cands.insert(0, ab)
    for c in cands:
        if len(c.split()) >= need and len(c) > 200:
            return c, False, True
    return max(cands, key=len), False, False


def code_check(paras: list, ref: str, sub: str = "") -> dict:
    out_n = _norm(" ".join(p.lstrip("§") for p in paras) + " " + sub)  # התקציר מודפס בנפרד מתחת לכותרת
    sents = [x.strip() for x in re.split(r"(?<=[.!?:])\s+|\n+", ref) if len(_norm(x)) > 25]
    miss = [x for x in sents if _norm(x)[:35] not in out_n or _norm(x)[-35:] not in out_n]
    total = sum(len(_norm(x)) for x in sents) or 1
    rn = _norm(ref)
    extra = [k for k, p in enumerate(paras) if not p.startswith("§§") and _norm(p)[:50] not in rn]
    return {"cov": 1 - sum(len(_norm(x)) for x in miss) / total, "miss": miss, "extra": extra}


def _loose(hay: str, needle: str):
    """מיקום של needle בתוך hay בלי תלות ברווחים/פיסוק/סוגי מירכאות. מחזיר (start, end) או None."""
    toks = re.findall(r"\w+", needle or "")
    if not toks:
        return None
    m = re.search(r"(?<!\w)" + r"\W*".join(map(re.escape, toks)) + r"(?!\w)", hay)  # מילים שלמות בלבד
    return (m.start(), m.end()) if m else None


def gemini(prompt: str):
    global _gem_last, _gem_start
    if not GEMINI_KEY:
        return None
    _gem_start = _gem_start or time.time()
    for model in GEMINI_MODELS:
        if time.time() - _gem_start > AI_BUDGET and "lite" not in model:
            continue  # עבר הזמן - רק המודל המהיר
        for t in range(3):
            if time.time() - _gem_start > 2 * AI_BUDGET:
                print("::warning title=Gemini::time budget used up - rest without AI", flush=True)
                return None
            wait = 6.5 - (time.time() - _gem_last)  # מסלול חינמי: עד ~10 בקשות בדקה
            if wait > 0:
                time.sleep(wait)
            _gem_last = time.time()
            print(f"  gemini {model} try {t} ({len(prompt)} chars)...", flush=True)
            try:
                r = requests.post(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                                  headers={"x-goog-api-key": GEMINI_KEY, "Content-Type": "application/json"},
                                  json={"contents": [{"parts": [{"text": prompt}]}],
                                        "generationConfig": {"responseMimeType": "application/json", "temperature": 0}},
                                  timeout=(15, 50 if "lite" in model else 90))
            except Exception as e:  # noqa: BLE001
                print(f"::warning title=Gemini::{type(e).__name__}", flush=True)
                break  # איטי מדי - מודל הבא
            emsg = ""
            if r.status_code != 200:
                try:
                    emsg = r.json().get("error", {}).get("message", "")[:400]
                except Exception:  # noqa: BLE001
                    emsg = r.text[:300]
            print(f"  gemini -> {r.status_code} in {time.time() - _gem_last:.0f}s {emsg}", flush=True)
            if r.status_code == 404:
                print(f"::notice title=Gemini::model {model} not found - next", flush=True)
                break
            if r.status_code in (429, 500, 502, 503):
                if r.status_code == 429 and ("limit: 0" in r.text or "PerDay" in r.text):
                    break  # אין מכסה למודל הזה / נגמרה המכסה היומית - מודל הבא
                m = re.search(r'"retryDelay":\s*"(\d+)', r.text)
                time.sleep(min(int(m.group(1)) + 2, 65) if m else 15 * (t + 1))
                continue
            if r.status_code != 200:
                print(f"::warning title=Gemini {r.status_code}::{r.text[:300]}", flush=True)
                return None
            try:
                parts = r.json()["candidates"][0]["content"]["parts"]
                txt = "".join(p.get("text", "") for p in parts if not p.get("thought"))
                txt = re.sub(r"^```(?:json)?\s*|\s*```$", "", txt.strip())
                return json.loads(txt)
            except Exception as e:  # noqa: BLE001  תשובה שבורה - עוד ניסיון אחד
                print(f"::warning title=Gemini parse::{type(e).__name__}: {r.text[:300]}", flush=True)
                if t < 2:
                    continue
                return None
    return None


AI_PROMPT = """You are proofreading the automatic text extraction of a Hebrew newspaper opinion column, before it is printed in a booklet.
EXTRACTED = the paragraphs exactly as they will be printed, numbered P0, P1, ... Lines marked [כותרת] are subheadings.
SITE-ONLY = sentences that the automatic comparison found on the website but not in EXTRACTED (may be false alarms: photo captions, related-article teasers, the subtitle).

Report ONLY extraction problems, as operations:
- "insert": a SITE-ONLY sentence that really belongs to the column text and is missing. "text" = copied EXACTLY from SITE-ONLY; "p" = insert after paragraph p (-1 = at the very beginning).
- "delete": paragraph p is not part of the column text: site labels/menus, "read more"/join/newsletter prompts, photo captions, author bio or email line, a pull-quote or paragraph that duplicates text appearing elsewhere.
- "subhead": a subheading (short title line, not a sentence) is glued into paragraph p. "text" = the WHOLE subheading, all of its words, exactly as in p - it ends where the next real sentence begins. Prefer "subhead" over "split" whenever the glued text is a heading.
- "split": paragraph p clearly contains two paragraphs (an obvious change of topic, or a numbered item glued to the previous one). "at" = the exact first 5-10 words of the new paragraph, as they appear in p.
- "join": paragraph p was wrongly broken in the middle of a sentence; join it with p+1.
Never rewrite, correct spelling or change wording. Ignore differences in punctuation, quote marks, whitespace, and the headline/subtitle/byline (they are printed separately).
If everything is fine return no fixes. Problems that cannot be expressed with these operations go to "notes" (short, in Hebrew).
Answer JSON only: {"fixes":[{"op":"insert|delete|subhead|split|join","p":0,"text":"","at":"","why":"short Hebrew reason"}],"notes":[]}

Automatic code comparison: HINTS

EXTRACTED:
PARAS

SITE-ONLY:
REF"""


def apply_fixes(paras: list, fixes: list, ref: str, has_ab: bool, reliable: bool = True) -> tuple[list, list]:
    """מפעיל רק תיקונים שעוברים בדיקה מול הטקסט עצמו. מחזיר (פסקאות חדשות, תיאורי התיקונים שבוצעו)."""
    n = len(paras)
    groups = [[x] for x in paras]
    head = []  # הוספה לפני הפסקה הראשונה
    rn = _norm(ref)
    out_n = _norm(" ".join(p.lstrip("§") for p in paras))
    done = []
    good = [f for f in fixes[:40] if isinstance(f, dict) and isinstance(f.get("p"), int) and -1 <= f["p"] < n]
    for f in sorted(good, key=lambda f: -f["p"]):  # מהסוף להתחלה - המספור של הקודמות לא זז
        op, k = f.get("op"), f["p"]
        why = str(f.get("why", ""))[:80]
        g = groups[k] if k >= 0 else head
        if op == "insert":
            sp = _loose(ref, f.get("text", ""))
            if not sp:
                continue
            e = sp[1]
            while e < len(ref) and ref[e] in ".!?:״\"'”)…":  # כולל סימן הסוף
                e += 1
            t = re.sub(r"\s+", " ", ref[sp[0]:e]).strip()
            nt = _norm(t)
            if len(nt) < 20 or nt[:40] in out_n:
                continue
            g.append(t)
            out_n += nt
            done.append(f"הושלם קטע חסר ({len(t.split())} מילים)" + (f" – {why}" if why else ""))
        elif op == "delete" and k >= 0 and g:
            p = g[0].lstrip("§")
            np_ = _norm(p)
            dup = any(np_ and np_ in _norm(q.lstrip("§")) for j, q in enumerate(paras) if j != k and len(_norm(q)) > len(np_) // 2)
            if dup or (reliable and np_[:50] not in rn) or (len(p) < 80 and (not has_ab or np_[:50] not in rn)):  # רק זבל / כפילות
                done.append(f"נמחק: \"{p[:60]}{'…' if len(p) > 60 else ''}\"" + (f" – {why}" if why else ""))
                groups[k] = []
        elif op in ("subhead", "split") and k >= 0:
            needle = f.get("text") if op == "subhead" else f.get("at")
            for j, x in enumerate(g):
                if x.startswith("§§"):
                    continue
                sp = _loose(x, needle)
                if not sp:
                    continue
                before, mid, after = x[:sp[0]].strip(), x[sp[0]:sp[1]].strip(), x[sp[1]:].strip()
                if op == "subhead":
                    if len(mid) > 120 or len(mid.split()) > 8 or len(after) < 30 or (before and not re.search(r"[.!?:״\"'”]$", before)):
                        break
                    g[j:j + 1] = ([before] if before else []) + ["§§" + mid.rstrip(".:")] + [after.lstrip(" .:–-")]
                    done.append(f"כותרת ביניים הופרדה: \"{mid[:50]}\"")
                else:
                    if len(before) < 30 or len(x) - sp[0] < 30:
                        break
                    g[j:j + 1] = [before, x[sp[0]:].strip()]
                    done.append("פסקה פוצלה" + (f" – {why}" if why else ""))
                break
        elif op == "join" and 0 <= k < n - 1 and g and groups[k + 1] and not g[-1].startswith("§§") \
                and not groups[k + 1][0].startswith("§§") and len(g[-1]) + len(groups[k + 1][0]) < 2500:
            g[-1] = g[-1] + " " + groups[k + 1].pop(0)
            done.append("חוברו שני חלקים של אותה פסקה")
    out = head + [x for g in groups for x in g if x and len(x.strip("§ ")) > 1]
    return out, done[::-1]


def review(a: dict, wk: dict, fresh: bool = False) -> dict:
    """בודק טור אחד מול האתר ומתקן במקום (a['paras']). מחזיר רשומת דוח."""
    if "okn.co.il" in a.get("url", ""):  # מתוך PDF - אין אתר להשוות אליו
        a["h"] = hashlib.sha1("\n".join(a["paras"]).encode()).hexdigest()[:12]
        return {"writer": a["writer"], "done": [], "notes": [], "ai": False, "cov": None}
    page = a.get("page_has") or ""
    if not page:
        _, page = fetch(a["url"], il=any(s[0] in NEEDS_IL for w in WRITERS if w[0] == a["writer"] for s in w[2]))
    paras = a["paras"]
    ref, has_ab, reliable = ref_of(page, sum(len(p.split()) for p in paras))
    sub = a.get("sub", "")
    h = hashlib.sha1("\n".join(paras).encode()).hexdigest()[:12]
    rec = {"writer": a["writer"], "done": [], "notes": [], "ai": False}
    cache = wk.setdefault("ai", {})
    c = cache.get(a["url"])
    if c and c.get("h") == h and not fresh:
        fixes, notes, rec["ai"] = c.get("fixes", []), c.get("notes", []), c.get("ai", False)
    else:
        chk = code_check(paras, ref, sub) if ref else {"cov": 1, "miss": [], "extra": []}
        fixes, notes = [], []
        if GEMINI_KEY and ref and os.environ.get("COLUMNS_AI") == "1":  # 18/12: AI כבוי (מחק פסקאות אמיתיות אצל כספית)
            hints = (f"{chk['cov']:.0%} of the website text is in EXTRACTED"
                     + ("; paragraphs not found on the website (junk?): " + ", ".join(f"P{k}" for k in chk["extra"][:20])
                        if chk["extra"] and reliable else ""))
            pl = "\n".join(f"P{k}: " + ("[כותרת] " + p[2:] if p.startswith("§§") else p) for k, p in enumerate(paras))
            only = "\n".join("- " + x[:400] for x in chk["miss"][:25]) if reliable else ""
            res = gemini(AI_PROMPT.replace("HINTS", hints).replace("PARAS", pl[:45000]).replace("REF", only or "(none)"))
            if isinstance(res, dict):
                rec["ai"] = True
                fixes = [f for f in res.get("fixes") or [] if isinstance(f, dict)]
                notes = [str(x)[:200] for x in res.get("notes") or [] if str(x).strip()][:5]
        if not rec["ai"] and reliable and chk["cov"] < 0.97:
            notes.append(f"לפי השוואה לאתר חסרים כ-{1 - chk['cov']:.0%} מהטקסט")
        cache[a["url"]] = {"h": h, "fixes": fixes, "notes": notes, "ai": rec["ai"]}
    new, done = apply_fixes(paras, fixes, ref, has_ab, reliable) if fixes else (paras, [])
    a["paras"] = new
    rec["done"], rec["notes"] = done, notes
    after = code_check(new, ref, sub) if ref and reliable else {"cov": None}
    rec["cov"] = round(after["cov"], 3) if after["cov"] is not None else None
    a["h"] = hashlib.sha1("\n".join(new).encode()).hexdigest()[:12]
    print(f"::notice title=CHECK {a['writer']}::cov={rec['cov']} ref={'ab' if has_ab else 'html'}{'' if reliable else '(partial)'} ai={rec['ai']} fixed={len(done)} notes={len(notes)}"
          + "".join(f" | {d}" for d in done)[:600], flush=True)
    return rec


def report_html(recs: list) -> str:
    ok = [r for r in recs if not r["done"] and not r["notes"]]
    ai = any(r["ai"] for r in recs)
    rows = []
    for r in recs:
        if r["done"] or r["notes"]:
            items = "".join(f"<li>🔧 {esc(d)}</li>" for d in r["done"]) + "".join(f"<li>⚠️ {esc(x)}</li>" for x in r["notes"])
            cov = f" ({r['cov']:.0%} מהטקסט שבאתר)" if r.get("cov") is not None else ""
            rows.append(f"<li><b>{esc(r['writer'])}</b>{cov}<ul style='margin:2px 0'>{items}</ul></li>")
    how = "השוואה לאתר + בדיקת AI" if ai else "השוואה לאתר"
    return (f"<div style='background:#f6f1e7;border-radius:10px;padding:8px 14px;margin:12px 0;font-size:14px'>"
            f"<b>🔍 בדיקה ({how}):</b> {len(ok)} מתוך {len(recs)} טורים תקינים בלי שינוי."
            + (f"<ul style='margin:4px 0'>{''.join(rows)}</ul>" if rows else "") + "</div>")


def render_pdf(arts: list, fmt: str, title: str, hdate: str, fri: date, toc_on: bool = True):
    """מחזיר (נתיב PDF, הסבר הדפסה ב-HTML)."""
    from weasyprint import HTML
    name = f"טורי סוף השבוע {title} {fmt}".strip().replace("  ", " ")
    final = f"out/{name}.pdf"
    lvl = toc_level(arts, fmt, title, hdate, fri) if toc_on else 0
    if fmt == "A5":
        doc = HTML(string=build_html(arts, "A5", title, hdate, fri, lvl=lvl, toc_on=toc_on)).render()
        n = len(doc.pages)
        pad = (-n) % 4
        doc = HTML(string=build_html(arts, "A5", title, hdate, fri, pad, lvl=lvl, toc_on=toc_on)).render() if pad else doc
        doc.write_pdf("out/a5_pages.pdf")
        sheets = impose_booklet("out/a5_pages.pdf", final)
        how = (f"<p>📖 <b>חוברת A5</b>: {len(doc.pages)} עמודים על {sheets} דפי A4.</p>"
               "<p><b>איך מדפיסים:</b> הדפסה <b>דו-צדדית</b>, <b>היפוך בצד הקצר</b> (Flip on short edge), בגודל אמיתי (100%). "
               "מניחים את כל הדפים יחד, מקפלים באמצע ומהדקים בקיפול.</p>")
    else:
        try:
            doc = HTML(string=build_html(arts, "A4", title, hdate, fri, lvl=lvl, toc_on=toc_on)).render()
        except Exception as e:  # noqa: BLE001  באג בפריסת טורים - כל כתבה לחוד, ואם עדיין נכשל: טור אחד
            print(f"::warning title=A4 columns::{type(e).__name__} - retry", flush=True)
            try:
                doc = HTML(string=build_html(arts, "A4", title, hdate, fri, lvl=lvl, toc_on=toc_on).replace(".body { column-count: 2;", ".body { column-count: 2; column-fill: auto;")).render()
            except Exception:  # noqa: BLE001
                doc = HTML(string=build_html(arts, "A4", title, hdate, fri, lvl=lvl, toc_on=toc_on).replace("column-count: 2", "column-count: 1")).render()
        doc.write_pdf(final)
        how = (f"<p>📄 <b>A4 בשני טורים</b>: {len(doc.pages)} עמודים ממוספרים.</p>"
               "<p><b>איך מדפיסים:</b> הדפסה <b>דו-צדדית</b> (היפוך בצד הארוך), בגודל אמיתי (100%).</p>")
    return final, how


def do_build(v: str | None = None, auto: bool = False, note: str = "", quiet: bool = False, to_addr: str | None = None):
    """auto = הפעלה אוטומטית מהשרת (בלי חתימה). note = הערה במייל. quiet = בדיקה בלי מייל, עם שמירת מצב.
    מחזיר {"added": [...], "changed": [...]} בבדיקה."""
    def b64(x: str) -> str:
        return base64.b64decode(x + "=" * (-len(x) % 4)).decode("utf-8", "replace") if x else ""
    if v is None:
        v = b64(os.environ.get("V_B64", "")) or os.environ.get("ARG", "")
        if v == "nomail":
            v = os.environ.get("TESTV", "")
    sig = b64(os.environ.get("S_B64", ""))
    parts = v.split("|")
    w, ids, fmt = parts[0], [i for i in (parts[1] if len(parts) > 1 else "").split(",") if i], (parts[2] if len(parts) > 2 else "A5")
    fmt = "A4" if fmt.upper() == "A4" else "A5"
    share = "G" in parts[3:]  # כפתור "שלח לכל שאר הנמענים" (רק במייל של אריה)
    check = len(parts) > 3 and parts[3] == "V"  # כפתור "בדוק ותקן": בדיקה מחדש + טורים שעלו מאוחר → מתוקן / "תקין"
    nomail = "N" in parts[3:]  # ידני: בלי מייל (רק לוג)
    toc_on = "X" not in parts[3:]  # X = בלי תוכן עניינים (מנויים)
    tag = next((x[2:] for x in parts[3:] if x.startswith("T:")), "")
    if os.environ.get("GITHUB_EVENT_NAME") == "workflow_dispatch":  # ידני בלבד: הערה בראש המייל
        note = note or next((x[2:] for x in parts[3:] if x.startswith("M:")), "")  # ידני: תוספת לנושא המייל (למשל "מתוקן")
    trusted = auto or os.environ.get("GITHUB_EVENT_NAME") == "workflow_dispatch"
    if not trusted and not hmac.compare_digest(sig, sign(w, "share" if share else "check" if check else "cols")):
        sys.exit("bad signature")
    week, _, r = w.partition("~")
    r = int(r) if r.isdigit() else 0
    if r >= len(RECIPIENTS) or (share and r):
        sys.exit(f"no recipient #{r}")
    to = to_addr or RECIPIENTS[r]  # to_addr = מנוי קבוע (COLUMNS_SUBS) - בלי כפתורים, לא נרשם כבחירה של אריה
    state = load_state()
    wk = state.get("weeks", {}).get(week)
    if not wk:
        sys.exit(f"no week {week}")
    if share:
        if not GROUP:
            send_mail("📰 טורי סוף השבוע - אין קבוצה", "<p>לא הוגדרו נמענים לקבוצה (secret בשם COLUMNS_GROUP ב-nosh-line-ops).</p>")
            return
        if len(ids) < 3:  # 20/12: קובץ קטן (טור אחד-שניים, למשל מה שהועבר לקציר) לא נשלח לקבוצה גם אם לחצו על הכפתור
            send_mail("📰 טורי סוף השבוע - לא נשלח לקבוצה",
                      "<p>הכפתור הזה היה בקובץ עם פחות מ-3 טורים, אז לא שלחתי אותו לכל הקבוצה.</p>")
            return
        key = f"{','.join(sorted(ids))}|{fmt}|{wk.get('rev', 0)}"  # rev עולה אחרי כל "מתוקן" - אפשר לשלוח לקבוצה שוב
        if key in wk.get("shared", []) and not os.environ.get("FORCE"):
            send_mail("📰 טורי סוף השבוע - כבר נשלח לקבוצה",
                      "<p>הקובץ הזה כבר נשלח לכל הקבוצה השבוע, אז לא שלחתי אותו שוב.</p>")
            return
    fri = date.fromisoformat(week)
    since = datetime.combine(fri - timedelta(days=6), datetime.min.time(), IL_TZ)
    added = []
    if check:  # טורים שלא עלו בזמן הסריקה - אולי עלו בינתיים (קלמן 27/11, 4/12). מקבלים מספר חדש, הישנים לא זזים
        since2 = datetime.combine(fri - timedelta(days=1), datetime.min.time(), IL_TZ)
        until2 = datetime.combine(fri, datetime.min.time(), IL_TZ).replace(hour=16)
        have = {it["writer"] for it in wk["items"]}
        nxt = max([int(it["id"][1:]) for it in wk["items"] if it["id"][1:].isdigit()] + [-1]) + 1
        for name, paper, sources in WRITERS:
            if name in have:
                continue
            try:
                found = [a for a in find_columns(name, sources, since2 - timedelta(hours=36) if name in EARLY else since2, until2)
                         if status_of(a) == 1]
            except Exception as e:  # noqa: BLE001
                print(f"::warning title=LATE {name}::{type(e).__name__}: {e}", flush=True)
                continue
            if found:
                a = main_pick(found)
                it = {"writer": name, "paper": paper, "url": a["url"], "title": a["title"], "sub": a["sub"][:300], "date": a["date"],
                      "status": 1, "default": 1, "words": sum(len(p.split()) for p in a["paras"]), "id": f"i{nxt}", "late": 1}
                nxt += 1
                wk["items"].append(it)
                added.append(it)
                wk["missing"] = [m for m in wk.get("missing", []) if m != name]
                print(f"::notice title=LATE {name}::{a['title'][:60]}", flush=True)
        ids = ids + [it["id"] for it in added]
        # טורים מאוחרים שנוספו בבדיקה קודמת (למשל לחיצה כפולה על "בדוק שוב" - 11/12) נכנסים גם הם
        ids = ids + [it["id"] for it in wk["items"] if it.get("late") and it["id"] not in ids]
    chosen = [it for it in wk["items"] if it["id"] in ids] or [it for it in wk["items"] if it.get("default")]
    arts, skipped = [], []
    for it in chosen:
        a = None
        if it.get("url"):
            for t in range(3):  # 18/12: בשבע לא ענה כמה דקות - 4 טורים נפלו בשקט. מנסים שוב
                a = get_article(it["url"], il=any(s[0] in NEEDS_IL for w in WRITERS if w[0] == it["writer"] for s in w[2]))
                if a and not a.get("err") and status_of(a) == 1:
                    break
                print(f"::warning title=FETCH {it['writer']}::try {t} failed: {str((a or {}).get('err', ''))[:120]} status={status_of(a) if a else None}", flush=True)
                time.sleep(20)
        else:  # לא עלה בזמן הסריקה - בודקים שוב
            srcs = next((w[2] for w in WRITERS if w[0] == it["writer"]), [])
            found = find_columns(it["writer"], srcs, since)
            a = found[0] if found else None
        if not a or a.get("err") or status_of(a) != 1:
            skipped.append(it["writer"])
            continue
        a.update({"writer": it["writer"], "paper": it["paper"], "id": f"a{len(arts)}"})
        a["title"] = a.get("title") or it.get("title", "")
        arts.append(a)
    if not arts:
        if to_addr:
            print(f"::warning title=SUB::no articles for subscriber ({', '.join(skipped)})", flush=True)
            return
        send_mail("📰 טורי סוף השבוע - לא נמצאו טורים", "<p>לא הצלחתי להוריד אף אחד מהטורים שסימנת.</p>", to=to)
        return
    order = {p: i for i, p in enumerate(PAPER_ORDER)}
    arts.sort(key=lambda a: (order.get(a["paper"], 99), [w[0] for w in WRITERS].index(a["writer"]) if a["writer"] in [w[0] for w in WRITERS] else 99))
    recs = []
    for a in arts:  # 18/12: בלי בדיקה אוטומטית בבנייה - רק בבדיקה (V) ידנית/של Claude
        if not check:
            a["h"] = hashlib.sha1("\n".join(a["paras"]).encode()).hexdigest()[:12]
            continue
        try:
            recs.append(review(a, wk, fresh=check))
        except Exception as e:  # noqa: BLE001  בדיקה שנכשלה לא עוצרת את הקובץ
            print(f"::warning title=CHECK {a['writer']}::{type(e).__name__}: {e}", flush=True)
            a["h"] = hashlib.sha1("\n".join(a["paras"]).encode()).hexdigest()[:12]
    sigs = wk.setdefault("sig", {})
    changed = []
    if check:
        for a, rec in zip(arts, recs):
            if (a["url"] in sigs and sigs[a["url"]] != a["h"]) or (a["url"] not in sigs and rec["done"]):
                changed.append(a["writer"])
    for a in arts:
        sigs[a["url"]] = a.get("h", "")
    if check and quiet:  # בדיקה אוטומטית בלי קובץ (אריה עוד לא בחר): התיקונים נשמרים לבנייה הבאה
        save_state(state)
        return {"added": [it["writer"] for it in added], "changed": changed}
    if check and not changed and not added and not nomail:
        send_mail(f"📰 טורי סוף השבוע {wk.get('title', '')} - נבדק ✓",
                  (f"<p><b>{esc(note)}</b></p>" if note else "") + "<p>בדקתי שוב את כל הטורים שבחרת מול האתרים - <b>אין מה לתקן</b>, הקובץ שקיבלת הוא הסופי.</p>"
                  + report_html(recs) + (f"<p>עדיין לא עלו: {esc(', '.join(wk.get('missing', [])))}</p>" if wk.get("missing") else ""),
                  to=to)
        save_state(state)
        return {"added": [], "changed": []}
    if check:
        wk["rev"] = wk.get("rev", 0) + 1
        tag = tag or "מתוקן"
    from weasyprint import HTML
    title, hdate = wk.get("title", ""), wk.get("hdate", "")
    if not title:
        p, hdate = parsha_and_date(fri)
        title = f"פרשת {p}" if p else ""
    os.makedirs("out", exist_ok=True)
    # 20/12: לאריה (ולקבוצה) תמיד שני הקבצים - A4 וגם חוברת A5 (חלק מהחבר'ה רוצים A4 וחלק A5). איציק ומנויים - הפורמט שלהם
    fmts = ["A4", "A5"] if (r == 0 and not to_addr and "S" not in parts[3:]) else [fmt]  # S = רק הפורמט שנבחר (ידני)
    files, hows = [], []
    for f_ in fmts:
        fn, hw = render_pdf(arts, f_, title, hdate, fri, toc_on)
        files.append(fn)
        hows.append(hw)
    how = "".join(hows)
    name = f"טורי סוף השבוע {title} {' + '.join(fmts)}".strip().replace("  ", " ")
    final = files
    lst = "".join(f"<li><b>{esc(a['writer'])}</b> ({esc(a['paper'])}) – {esc(a['title'])}</li>" for a in arts)
    skip = (f"<p>⚠️ לא נכנסו (לא עלו / בתשלום): {esc(', '.join(skipped))}</p>" if skipped else "")
    if os.environ.get("ARG") == "nomail" or os.environ.get("NOMAIL") or nomail:
        print("::notice title=BUILD::" + ", ".join(final) + f" | changed={changed} added={[it['writer'] for it in added]}", flush=True)
        if os.environ.get("STATE_OUT"):  # בדיקה: לא נוגעים במצב האמיתי
            json.dump(state, open(os.environ["STATE_OUT"], "w"), ensure_ascii=False)
        return
    head = f"<h3 style='margin:0'>טורי סוף השבוע {esc(title)}</h3>{how}<ol>{lst}</ol>"
    if note:
        head = f"<p style='background:#fff4d6;border-radius:8px;padding:6px 12px'>{esc(note)}</p>" + head
    if share:  # לכל הקבוצה בעותק נסתר, במנות של עד 90. אריה מקבל במקום עותק - מייל אישור "נשלח לקבוצה" (01/01: שני מיילים זהים בלבלו)
        for i in range(0, len(GROUP), BCC_CHUNK):
            send_mail(f"📰 {name}", head + "<p>שבת שלום!</p>", final, to=GMAIL_USER, bcc=GROUP[i:i + BCC_CHUNK], label=False, only_bcc=True)
        wk.setdefault("shared", []).append(f"{','.join(sorted(ids))}|{fmt}|{wk.get('rev', 0)}")
        save_state(state)
        last = _last_build(wk)
        mine = bool(last) and sorted(last[0]) == sorted(it["id"] for it in chosen)  # כבר יש לו אותו קובץ
        send_mail(f"✓ נשלח לקבוצה ({len(GROUP)}) - טורי סוף השבוע {title}",
                  receipt_html(wk, arts, skipped, [it["id"] for it in chosen], fmts, mine), None if mine else final, to=GMAIL_USER)
        return
    btn_css = ("display:inline-block;padding:10px 22px;border-radius:24px;color:#fff;font-weight:bold;"
               "font-size:16px;text-decoration:none;margin-left:8px")
    check_btn = ""
    if CLICK_URL and os.environ.get("COLUMNS_CHECK_BTN") == "1":  # 18/12: כפתור הבדיקה הוסר
        cv = f"{w}|{','.join(it['id'] for it in chosen)}|{fmt}|V"
        clink = f"{CLICK_URL}?k=cols&id={quote(cv)}&s={sign(w, 'check')}"
        check_btn = (f'<p style="margin:14px 0 2px"><a href="{html.escape(clink)}" style="{btn_css};background:#7a5c2e">🔍 בדוק שוב ותקן</a></p>'
                     '<p style="color:#8a7a62;font-size:13px;margin:0">בודק שוב מול האתרים (וגם טורים שעלו מאוחר). '
                     'אם יש שינוי - יגיע קובץ "מתוקן", ואם לא - מייל קצר שהכול תקין.</p>')
    changes = ""
    if check:
        changes = ("<p>" + (f"🆕 נוספו (עלו מאוחר): <b>{esc(', '.join(it['writer'] for it in added))}</b><br>" if added else "")
                   + (f"🔧 תוקנו: <b>{esc(', '.join(changed))}</b>" if changed else "") + "</p>")
    share_btn = ""
    if r == 0 and GROUP and CLICK_URL and not to_addr and "S" not in parts[3:] and len(chosen) >= 3:
        sv = f"{w}|{','.join(it['id'] for it in chosen)}|{fmt}|G"
        link = f"{CLICK_URL}?k=cols&id={quote(sv)}&s={sign(w, 'share')}"
        share_btn = (f'<p style="margin:18px 0 4px"><a href="{html.escape(link)}" style="display:inline-block;padding:12px 26px;'
                     'border-radius:24px;background:#2e7d32;color:#fff;font-weight:bold;font-size:17px;text-decoration:none">'
                     f'📤 שלח לכל שאר הנמענים ({len(GROUP)})</a></p>'
                     '<p style="color:#8a7a62;font-size:13px;margin:0">אותו קובץ בדיוק יישלח לכל הקבוצה בעותק נסתר.</p>')
    if tag:
        head = f"<p style='font-size:17px'><b>🔧 {esc(tag)}</b></p>" + head
    if r == 0 and not to_addr and "S" not in parts[3:]:  # 08/01: בכותרת תמיד ברור ממה מדפיסים
        if "F" in parts[3:] and os.environ.get("GITHUB_EVENT_NAME") == "workflow_dispatch" and not skipped:
            wk["checked"] = sorted(set(wk.get("checked", [])) | {it["id"] for it in chosen})
        st, line, color = status_line(wk, [it["id"] for it in chosen], skipped, fri)
        tag = st + (f" ({tag})" if tag else "")
        head = f"<p style='background:{color};border-radius:8px;padding:8px 12px;font-size:16px'><b>{line}</b></p>" + head
    send_mail(f"📰 {name}" + (f" - {tag}" if tag else ""),
              head + changes + ("" if to_addr else skip) + (report_html(recs) if recs else "") + share_btn + check_btn
              + ("" if to_addr else "<p>שבת שלום!</p>"), final, to=to)
    if to_addr:
        wk.setdefault("subs_sent", []).append(to_addr)
        save_state(state)
        return {"added": [], "changed": []}
    wk.setdefault("built", []).append({"at": datetime.now(IL_TZ).isoformat()[:16], "fmt": fmt, "n": len(arts), "r": r,
                                       "ids": [it["id"] for it in chosen]})
    save_state(state)
    return {"added": [it["writer"] for it in added], "changed": changed}


# ---------- אוטומטי בשישי (12/12): 10:30 בדיקה, 14:00 שליחה לקבוצה אם אריה לא שלח ----------
AUTO_NOTE = "השבוע לא נעשה סריקה משנית על הקונטרס, אז ייתכנו טעויות קטנות."


def is_checked(wk: dict, ids: list) -> bool:
    """כל הטורים האלה עברו את הבדיקה של Claude (שישי 11:00)."""
    return bool(ids) and set(ids) <= set(wk.get("checked", []))


def status_line(wk: dict, ids: list, skipped: list, fri: date) -> tuple[str, str, str]:
    """(תוספת לכותרת המייל, משפט בראש המייל, צבע) - לקובץ שנשלח לאריה."""
    if skipped:
        return "⚠️ חסרים טורים", f"⚠️ לא להדפיס עדיין: לא נכנסו {esc(', '.join(skipped))}.", "#fde2dc"
    if is_checked(wk, ids):
        return "✅ סופי - להדפסה", "✅ הקובץ הזה נבדק. ממנו מדפיסים.", "#dff3e0"
    if datetime.now(IL_TZ) < datetime.combine(fri, datetime.min.time(), IL_TZ).replace(hour=11, minute=30):
        return "⏳ לפני בדיקה", '⏳ הקובץ עוד לא נבדק. אחרי הבדיקה של שישי ב-11:00 יגיע מייל "סופי - להדפסה".', "#fff4d6"
    return "לא נבדק", "הקובץ הזה לא עבר בדיקה, אז ייתכנו בו טעויות קטנות.", "#fff4d6"


def receipt_html(wk: dict, arts: list, skipped: list, ids: list, fmts: list, mine: bool) -> str:
    """אישור לאריה אחרי השליחה לקבוצה: מי קיבל ומה."""
    ok = is_checked(wk, ids) and not skipped
    rows = [(f"הקבוצה ({len(GROUP)})", f"{len(arts)} טורים, {' + '.join(fmts)}", datetime.now(IL_TZ).strftime("%H:%M"))]
    lastr = {}
    for b in wk.get("built", []):
        if b.get("r", 0):
            lastr[b["r"]] = b
    for r_, b in sorted(lastr.items()):
        if r_ < len(RECIPIENTS):
            rows.append((RECIPIENTS[r_], f"{b.get('n')} טורים, {b.get('fmt')}", b.get("at", "")[11:16]))
    for addr, writers, f_, _t in SUBS:
        rows.append((addr, ", ".join(writers) + f", {f_}", "✓" if addr in wk.get("subs_sent", []) else "עוד לא נשלח"))
    td = "style='border-bottom:1px solid #ddd;padding:5px 10px;text-align:right'"
    tbl = "".join("<tr>" + "".join(f"<td {td}>{esc(str(c))}</td>" for c in row) + "</tr>" for row in rows)
    return (f"<p style='background:{'#dff3e0' if ok else '#fff4d6'};border-radius:8px;padding:8px 12px;font-size:16px'><b>"
            + ("✓ נשלחה לקבוצה הגרסה שנבדקה." if ok else "✓ נשלח לקבוצה. הקובץ לא עבר בדיקה.") + "</b></p>"
            + (f"<p>⚠️ לא נכנסו: {esc(', '.join(skipped))}</p>" if skipped else "")
            + f"<table style='border-collapse:collapse'><tr><th {td}>מי</th><th {td}>מה</th><th {td}>מתי</th></tr>{tbl}</table>"
            + "<p>הטורים: " + esc(", ".join(a["writer"] for a in arts)) + "</p>"
            + ("<p>זה אותו קובץ שכבר קיבלת במייל, אז הוא לא מצורף שוב.</p>" if mine else "<p>הקובץ מצורף.</p>")
            + "<p style='color:#8a7a62;font-size:13px'>הקבוצה: " + esc(", ".join(GROUP)) + "</p>")


def _last_build(wk: dict):
    """הבחירה האחרונה של אריה השבוע (ids, פורמט) - או None אם עוד לא בנה."""
    for b in reversed(wk.get("built", [])):
        if b.get("r", 0) == 0:
            ids = b.get("ids") or [it["id"] for it in wk.get("items", []) if it.get("status") == 1]
            return ids, b.get("fmt", "A5")
    return None


def _all_ids(wk: dict) -> list:
    return [it["id"] for it in wk.get("items", []) if it.get("status") == 1]


def auto_run(arg: str) -> None:
    kind, _, d = arg.partition(":")
    d, _, flag = d.partition(":")
    t = "|N" if flag == "N" else ""  # בדיקה ידנית: בלי מיילים
    week = d or week_friday(datetime.now(IL_TZ)).isoformat()
    wk = load_state().get("weeks", {}).get(week)
    if not wk or not wk.get("items"):
        if kind == "autocheck":
            print(f"::warning title=AUTO::no items for {week}", flush=True)
            return
        do_scan(f"force:{week}")  # השרת פספס את הסריקות - סורקים עכשיו (שולח גם מייל בחירה)
        wk = load_state().get("weeks", {}).get(week)
        if not wk or not wk.get("items"):
            return
    if not t:
        send_subs(week, late=True)  # מנוי שהכותב שלו לא עלה בזמן הסריקה - מנסים שוב (10:30 / 14:00)
        wk = load_state().get("weeks", {}).get(week) or wk
    last = _last_build(wk)
    if kind == "autocheck":  # 18/12: בוטל - Claude בודק בעצמו בשישי ב-11:00
        print(f"::notice title=AUTOCHECK::disabled (Claude checks at 11:00)", flush=True)
        return
    if kind == "autocheck_old":
        if last:  # אריה כבר בחר: בדיקה מלאה של הבחירה שלו → "מתוקן" או "נבדק ✓" במייל
            ids, fmt = last
            print(f"::notice title=AUTOCHECK::{week} his build {fmt} {len(ids)} cols", flush=True)
            do_build(f"{week}|{','.join(ids)}|{fmt}|V{t}", auto=True, note="🤖 בדיקה אוטומטית של 10:30")
            return
        # עוד לא בחר: בודקים הכול בשקט (התיקונים נשמרים לבנייה), ואם עלו טורים מאוחרים - מייל בחירה מעודכן
        res = do_build(f"{week}|{','.join(_all_ids(wk))}|A5|V{t}", auto=True, quiet=True) or {}
        print(f"::notice title=AUTOCHECK::{week} quiet {res}", flush=True)
        if res.get("added") and not t:
            wk = load_state()["weeks"][week]
            built = {b.get("r", 0) for b in wk.get("built", [])}
            for r, to in enumerate(RECIPIENTS):
                if r not in built:
                    _selection_mail(f"{week}~{r}" if r else week, wk, to)
        return
    if kind == "autosend":
        if wk.get("shared"):
            print(f"::notice title=AUTOSEND::{week} already shared by Arye - nothing to do", flush=True)
            return
        if not GROUP:
            print("::warning title=AUTOSEND::no COLUMNS_GROUP", flush=True)
            return
        if last:
            ids, fmt = last
        else:  # לא בחר בכלל: כל הטורים, חוברת A5 (קודם בדיקה + טורים שעלו מאוחר)
            do_build(f"{week}|{','.join(_all_ids(wk))}|A5|V{t}", auto=True, quiet=True)
            ids, fmt = _all_ids(load_state()["weeks"][week]), "A5"
        print(f"::notice title=AUTOSEND::{week} {fmt} {len(ids)} cols -> group ({len(GROUP)})", flush=True)
        do_build(f"{week}|{','.join(ids)}|{fmt}|G{t}", auto=True, note="" if is_checked(wk, ids) else AUTO_NOTE)
        return
    sys.exit(f"unknown auto {kind}")


# ---------- בדיקות ----------
NAMES = [w[0] for w in WRITERS]


def probe(arg: str) -> None:
    from lxml import html as LH
    for url in [u.strip() for u in arg.split(";;") if u.strip()]:
        il = url.startswith("IL:")
        url = url[3:] if il else url
        rx = ""
        if "~~" in url:
            url, rx = url.split("~~", 1)
        if url.startswith("FULL:"):  # אבחון: כל הפסקאות שיצאו מול מבנה ה-HTML של הדף
            st, page = fetch(url[5:], il=il)
            ld = ld_article(page)
            ab = ld.get("articleBody") or ""
            print(f"\n===== FULL {url[5:]} st={st} articleBody={len(ab)} nl={ab.count(chr(10))}")
            for i, p_ in enumerate(body_paragraphs(page, ld)):
                print(f"  P{i:02d} [{len(p_)}] {p_[:160]}")
            m = re.search(r"<article.*?</article>", page, re.S) or re.search(r"<body.*", page, re.S)
            blk = m.group(0) if m else page
            for t, inner in re.findall(r"<(h[1-6]|p|blockquote|strong|b)\b[^>]*>(.*?)</\1>", blk, re.S)[:400]:
                txt = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", "", inner))).strip()
                if len(txt) > 3:
                    print(f"  H<{t}> {txt[:140]}")
            continue
        if url.startswith("PDF:"):  # אבחון: טקסט של PDF (עולם קטן) - איפה כל כותב ואיך הטקסט יוצא
            import fitz  # pymupdf
            r = requests.get(url[4:], timeout=120, headers={"User-Agent": "Mozilla/5.0"})
            doc = fitz.open(stream=r.content, filetype="pdf")
            print(f"\n===== PDF {url[4:]} st={r.status_code} pages={doc.page_count}")
            want = [w for w in (rx or "").split("|") if w]
            for i, pg in enumerate(doc):
                t = pg.get_text()
                flat = " ".join(t.split())
                hit = [w for w in want if w in flat or w[::-1] in flat]
                print(f"  PG{i+1:02d} {pg.rect.width:.0f}x{pg.rect.height:.0f} {'HIT ' + ','.join(hit) if hit else ''} | {flat[:110]}")
                if hit:
                    for b in pg.get_text("blocks"):
                        tx = " ".join(b[4].split())
                        if len(tx) > 2:
                            print(f"     B[{b[0]:.0f},{b[1]:.0f},{b[2]:.0f},{b[3]:.0f}] {tx[:170]}")
            continue
        if url.startswith("OKNL:"):  # אבחון עולם קטן: כל שורה שחולצה לטור, עם המיקום שלה (עטיפה סביב תמונה וכו')
            pdf, _, name = url[5:].partition("#")
            ex = okn_extract(_okn_doc(pdf), requests.utils.unquote(name)) or {"lines": []}
            print(f"\n===== OKNL {requests.utils.unquote(name)} page={ex.get('page')}")
            for k, t, bb, cr, left in ex["lines"]:
                print(f"  L{k} x{bb[0]:.0f}-{bb[2]:.0f} y{bb[1]:.0f} R{cr} l{left:.0f} | {t}")
            continue
        if url.startswith("FB3D:"):  # אבחון: נתוני ספר דפדוף (3D FlipBook) בדף - בשביל עולם קטן
            st, page = fetch(url[5:], il=il)
            print(f"\n===== FB3D {url[5:]} st={st}")
            for b in re.findall(r"FB3D_CLIENT_DATA[^']{0,60}'([A-Za-z0-9+/=]+)'", page):
                try:
                    print("  DATA:", base64.b64decode(b).decode("utf-8", "replace")[:6000])
                except Exception as e:  # noqa: BLE001
                    print("  b64 err", e)
            continue
        if url.startswith("AB:"):  # אבחון מיזוג: כל משפט ב-articleBody ואיפה נמצא
            st, page = fetch(url[3:], il=il)
            ab = ld_article(page).get("articleBody") or ""
            print(f"\n===== AB {url[3:]} len={len(ab)} nl={ab.count(chr(10))} lt={ab.count('<')}")
            print("  RAW:", repr(ab[:600]))
            abt = html.unescape(re.sub(r"<[^>]+>", "\n", ab))
            for x in re.split(r"(?<=[.!?])\s+|\n+", abt)[:80]:
                print(f"  S[{len(x)}] {x[:100]!r}")
            continue
        if url.startswith("ART:"):
            a = get_article(url[4:], il=il)
            a.pop("page_has", None)
            print(f"\n===== ART {url[4:]}\n", json.dumps({k: (v if k != "paras" else v[:3] + [f'... {len(v)} paras']) for k, v in a.items()},
                                                       ensure_ascii=False)[:3000])
            continue
        st, txt = fetch(url, il=il)
        print(f"\n===== {url} -> {st} len={len(txt)} il={il}")
        if rx:
            for m in list(re.finditer(rx, txt, re.S))[:40]:
                print("  RX:", m.group(0)[:400].replace("\n", " "))
            continue
        try:
            doc = LH.fromstring(txt)
        except Exception as e:  # noqa: BLE001
            print("  parse err", e, txt[:300])
            continue
        print("  TITLE:", (doc.findtext(".//title") or "").strip()[:150])
        seen = set()
        for a in doc.iter("a"):
            href = a.get("href") or ""
            if not href or href in seen:
                continue
            ctx = " ".join((a.text_content() or "").split())
            hit = [n for n in NAMES if n in ctx]
            if hit or re.search(r"(writer|author|journalist)", href, re.I):
                seen.add(href)
                print(f"  A[{','.join(hit)}] {urljoin(url, href)[:200]} | {ctx[:120]}")


def mail_file(arg: str) -> None:
    if os.environ.get("GITHUB_EVENT_NAME") != "workflow_dispatch":
        sys.exit("mailfile: manual only")
    url, name, subj = (arg.split("|") + ["", ""])[:3]
    import requests
    try:
        r = requests.get(url.strip(), headers=UA, timeout=120)
        r.raise_for_status()
    except Exception as e:  # noqa: BLE001  אתר שחוסם חו"ל - דרך השרת בישראל
        print("direct failed:", e, "- trying IL", flush=True)
        r = requests.get(url.strip(), headers=UA, timeout=180, proxies={"http": IL_PROXY, "https": IL_PROXY})
        r.raise_for_status()
    if not r.content.startswith(b"%PDF"):
        sys.exit(f"not a PDF ({r.headers.get('content-type')})")
    name = re.sub(r'[\\/:*?"<>|]', "", name.strip()) or os.path.basename(url.split("?")[0])
    path = f"out/{name if name.lower().endswith('.pdf') else name + '.pdf'}"
    with open(path, "wb") as f:
        f.write(r.content)
    send_mail(subj.strip() or os.path.basename(path), f'<p>הקובץ מצורף.</p><p style="color:#8a7a62;font-size:13px">{html.escape(url)}</p>', path, label=False)


def shot(arg: str) -> None:
    if os.environ.get("GITHUB_EVENT_NAME") != "workflow_dispatch":
        sys.exit("shot: manual only")
    import subprocess
    subprocess.run([sys.executable, "-m", "pip", "install", "-q", "playwright"], check=True)
    subprocess.run([sys.executable, "-m", "playwright", "install", "--with-deps", "chromium"], check=True,
                   stdout=subprocess.DEVNULL)
    from playwright.sync_api import sync_playwright
    url = arg.strip()
    files = []
    with sync_playwright() as pw:
        b = pw.chromium.launch()
        for name, vp in (("desktop", {"width": 1440, "height": 900}), ("mobile", {"width": 430, "height": 900})):
            pg = b.new_page(viewport=vp, locale="he-IL", user_agent=UA["User-Agent"])
            try:
                pg.goto(url, wait_until="load", timeout=60000)
            except Exception as e:  # noqa: BLE001  פרסומות שלא נגמרות לטעון - ממשיכים עם מה שיש
                print("goto:", type(e).__name__, flush=True)
            pg.wait_for_timeout(6000)
            pg.mouse.wheel(0, 20000)
            pg.wait_for_timeout(4000)
            pg.mouse.wheel(0, -20000)
            pg.wait_for_timeout(1500)
            f = f"out/shot-{name}.png"
            pg.screenshot(path=f, full_page=True)
            txt = pg.inner_text("body")
            print(name, "has צייץ:", "צייץ" in txt, flush=True)
            files.append(f)
        b.close()
    msg = EmailMessage()
    msg["From"] = f"טורי סוף השבוע <{GMAIL_USER}>"
    msg["To"] = GMAIL_USER
    msg["Subject"] = "📸 צילום דף: " + url
    msg.set_content(url)
    for f in files:
        with open(f, "rb") as fh:
            msg.add_attachment(fh.read(), maintype="image", subtype="png", filename=os.path.basename(f))
    with smtplib.SMTP_SSL("smtp.gmail.com", 465) as s_:
        s_.login(GMAIL_USER, GMAIL_PASS)
        s_.send_message(msg)
    print("shot mailed", flush=True)

def verify(arg: str) -> None:
    """ידני: משווה מה שנכנס לקובץ מול הדף המקורי. arg = DATE[|i0,i1...]"""
    wk_date, _, ids = arg.replace("+", "").partition("|")
    wk = load_state()["weeks"][wk_date]
    ids = [i for i in ids.split(",") if i]
    for it in wk["items"]:
        if ids and it["id"] not in ids:
            continue
        il = any(s[0] in NEEDS_IL for w in WRITERS if w[0] == it["writer"] for s in w[2])
        st, page = fetch(it["url"], il=il)
        a = get_article(it["url"], il=il)
        paras = a.get("paras", [])
        out_n = _norm(" ".join(p.lstrip("§") for p in paras))
        m = re.search(r"<article\b.*?</article>", page, re.S)
        blk = m.group(0) if m else page
        raw = [re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", "", x))).strip()
               for x in re.findall(r"<p\b[^>]*>(.*?)</p>", blk, re.S)]
        raw = [x for x in raw if len(x) > 50]
        ab = re.sub(r"<[^>]+>", " ", ld_article(page).get("articleBody") or "")
        ref_n = _norm(" ".join(raw) + " " + ab + " " + page)
        miss = [x for x in raw if _norm(x)[:60] not in out_n]
        extra = [p for p in paras if _norm(p.lstrip("§"))[:60] not in ref_n]
        words = sum(len(p.split()) for p in paras)
        rawords = sum(len(x.split()) for x in raw)
        abw = len(ab.split())
        print(f"\n##### {it['id']} {it['writer']} | {it['paper']} | st={st} | {it['url']}")
        print(f"  TITLE: {a.get('title')} | AUTHOR: {a.get('author')} | DATE: {a.get('date')} | free={a.get('free')}")
        print(f"  SUB: {a.get('sub','')[:200]}")
        print(f"  WORDS out={words} raw<p>={rawords} articleBody={abw} paras={len(paras)} subheads={sum(1 for p in paras if p.startswith('§§'))}")
        for p in paras[:2]:
            print(f"  FIRST: {p[:150]}")
        print(f"  LAST: {paras[-1][:200] if paras else ''}")
        for x in miss[:15]:
            print(f"  MISSING? [{len(x)}] {x[:220]}")
        if os.environ.get("VDIFF") or "+" in arg:
            for k, p_ in enumerate(paras):
                print(f"  P{k:02d} [{len(p_)}] {p_[:90]} ... {p_[-50:]}")
            for snt in re.split(r"(?<=[.!?:])\s+|\n+", html.unescape(ab)):
                if len(_norm(snt)) > 25 and _norm(snt)[:35] not in out_n:
                    print(f"  ABONLY: {snt.strip()[:260]}")
        for x in extra[:10]:
            print(f"  EXTRA? [{len(x)}] {x[:220]}")
        short = [p for p in paras if len(p) < 70 and not p.startswith("§§")]
        for x in short[:10]:
            print(f"  SHORT: {x}")
        sys.stdout.flush()


def main() -> None:
    step = os.environ.get("STEP", "scan")
    arg = os.environ.get("ARG", "")
    os.makedirs("out", exist_ok=True)
    if step == "check":  # רק בודק אילו ערכים חסרים ב-secrets (בלי להדפיס אותם)
        have = {"user": GMAIL_USER, "link": SECRET, "click": CLICK_URL, "GMAIL_APP_PASSWORD": GMAIL_PASS,
                "TS_OAUTH_CLIENT_ID": os.environ.get("TS_ID", ""), "COLUMNS_ALSO": ",".join(RECIPIENTS[1:]),
                "COLUMNS_GROUP": ",".join(GROUP), "GEMINI_API_KEY": GEMINI_KEY,
                "COLUMNS_SUBS": ",".join(x[0] for x in SUBS)}
        for n, v in have.items():
            print(f"::notice title=CHECK {n}::{'יש' if v else 'חסר'}", flush=True)
        return
    if step != "probe" and not arg.startswith("dry"):
        miss = [n for n, v in (("user", GMAIL_USER), ("GMAIL_APP_PASSWORD", GMAIL_PASS), ("link", SECRET), ("click", CLICK_URL)) if not v]
        if miss:
            sys.exit("::error title=COLUMNS secrets::חסר ב-secrets של nosh-line-ops: " + ", ".join(miss))
    if step == "probe":
        probe(arg)
    elif step in ("scan", "retry") and arg.split(":")[0] in ("autocheck", "autosend"):
        auto_run(arg)  # השרת (shows_agent) בשישי 10:30 / 14:00
    elif step in ("scan", "retry"):
        do_scan(arg)
    elif step == "resend":  # ידני: שולח שוב מייל בחירה מהרשימה השמורה (בלי סריקה). arg = DATE|r  (r = מספר נמען)
        wk_date, _, r = arg.partition("|")
        r = int(r or 0)
        wk = load_state()["weeks"][wk_date]
        _selection_mail(f"{wk_date}~{r}" if r else wk_date, wk, RECIPIENTS[r])
    elif step == "checked":  # ידני (Claude): סימון שהטורים נבדקו, בלי מייל. arg = DATE[|i0,i1...]
        wk_date, _, ids = arg.partition("|")
        state = load_state()
        wk = state["weeks"][wk_date]
        new = [i for i in ids.split(",") if i] or _all_ids(wk)
        wk["checked"] = sorted(set(wk.get("checked", [])) | set(new))
        save_state(state)
        print(f"::notice title=CHECKED::{wk_date} {len(wk['checked'])}", flush=True)
    elif step == "subs":  # ידני: שליחה למנויים הקבועים שעוד לא קיבלו. arg = DATE
        send_subs(arg or week_friday(datetime.now(IL_TZ)).isoformat(), late=True)
    elif step == "verify":
        verify(arg)
    elif step == "build":
        do_build()
    elif step == "shot":  # ידני בלבד: צילום מסך מלא של דף (דפדפן אמיתי, כולל JS) ושליחה במייל. arg = url
        shot(arg)
    elif step == "mailfile":  # ידני בלבד: מוריד קובץ (PDF) מקישור ושולח אותו במייל לאריה. arg = url|שם קובץ|נושא
        mail_file(arg)
    elif step == "labeltest":  # ידני: מייל קצר לעצמי ובדיקה שהוא נכנס לתווית ויוצא מהדואר הנכנס
        send_mail("📰 טורי סוף השבוע - בדיקת תיוג (אפשר למחוק)", "<p>אם המייל הזה בתווית <b>סוכנים/טורים לשבת</b> ולא בדואר הנכנס - התיוג עובד.</p>")
    else:
        sys.exit(f"unknown step {step}")


if __name__ == "__main__":
    main()

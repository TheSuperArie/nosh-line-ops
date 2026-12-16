"""אבחון: פריטים (קטעים) אחרונים ב-RSS של תוכניות 103 - כותרת, תאריך, אורך, קישור. Q = שמות מופרדים ב-;  או PIDS = מספרים."""
import html, os, re, urllib.parse, urllib.request
UA = {"User-Agent": "Mozilla/5.0"}
get = lambda u: urllib.request.urlopen(urllib.request.Request(u, headers=UA), timeout=40).read().decode("utf-8", "replace")
pids = [p for p in (os.environ.get("PIDS") or "").split(",") if p]
home = get("https://103fm.maariv.co.il/")
links = {}
for href, txt in re.findall(r'href="([^"]*?/program/[^"]+?\.aspx)"[^>]*>(.*?)</a>', home, re.S):
    t = re.sub(r"<[^>]+>", " ", html.unescape(txt)).strip()
    if t:
        links[href] = t
for q in [x for x in (os.environ.get("Q") or "").split(";") if x]:
    cand = [(h, t) for h, t in links.items() if all(w in t for w in q.split())]
    print("CAND", q, cand[:4])
    for h, t in cand[:1]:
        url = urllib.parse.quote(h if h.startswith("http") else "https://103fm.maariv.co.il" + h, safe=":/?=&.%")
        m = re.search(r"programId=(\d+)", get(url))
        print("PROG", q, url, m and m.group(1))
        if m:
            pids.append(m.group(1))
for pid in pids:
    x = get(f"https://103fm.maariv.co.il/rss/mediarss.aspx?programId={pid}")
    print("== PID", pid, re.search(r"<title>(.*?)</title>", x, re.S).group(1)[:80])
    for it in re.findall(r"<item>(.*?)</item>", x, re.S)[:30]:
        g = lambda tag: (re.search(rf"<{tag}[^>]*>(.*?)</{tag}>", it, re.S) or [None, ""])[1]
        cl = lambda s: re.sub(r"\s+", " ", html.unescape(re.sub(r"^<!\[CDATA\[|\]\]>$", "", s.strip())))
        enc = re.search(r'<enclosure[^>]*url="([^"]+)"[^>]*', it)
        print("ITEM", g("pubDate")[5:22], "|", cl(g("title"))[:90], "|", g("itunes:duration"), "|", (enc.group(0)[:160] if enc else "-"), "|", cl(g("description"))[:80])

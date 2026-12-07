"""אבחון 103FM: דף תוכנית/פרק - programId, קישורי mp3, פריטי 'המלאה'. env URLS (;;)"""
import html, os, re, urllib.request
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131 Safari/537.36"}
get = lambda u: urllib.request.urlopen(urllib.request.Request(u, headers=UA), timeout=40).read().decode("utf-8", "replace")
for u in [x for x in os.environ["URLS"].split(";;") if x]:
    print("=====", u)
    try:
        s = get(u)
    except Exception as e:
        print("ERR", e); continue
    print("LEN", len(s))
    if "rss" in u.lower() and "<item>" not in s:
        print("HEAD", re.sub(r"\s+", " ", s[:700]))
        print("TAGS", sorted(set(re.findall(r"<([a-zA-Z:]+)[ >]", s)))[:40])
        print("FULLCTX", [re.sub(r"\s+", " ", s[max(0, m.start()-300):m.end()+300]) for m in re.finditer("המלאה", s)][:2])
    if "rss" in u.lower():
        for it in re.findall(r"<item>(.*?)</item>", s, re.S)[:14]:
            g = lambda t: re.sub(r"\s+", " ", re.sub(r"^<!\[CDATA\[|\]\]>$", "", html.unescape((re.search(rf"<{t}>(.*?)</{t}>", it, re.S) or [0, ""])[1]).strip()))
            enc = re.search(r'<enclosure[^>]*url="([^"]+)"', it)
            print("ITEM", g("pubDate")[:16], "| T:", g("title")[:50], "| D:", g("description")[:90], "| full_in_desc:", "המלאה" in g("description"), "| enc:", enc and enc.group(1)[:140])
        continue
    print("PID", sorted(set(re.findall(r"programId[=\"':\s]+(\d+)", s, re.I)))[:10])
    print("AUD", sorted(set(re.findall(r"https?:[^\"'\s<>]+?\.(?:mp3|m4a|aac|m3u8)[^\"'\s<>]*", s.replace("\\/", "/"))))[:10])
    print("SRC", sorted(set(re.findall(r"(?:src|file|url|audio)[\"']?\s*[:=]\s*[\"']([^\"']{10,200})", s, re.I)))[:20])
    print("IDENT", sorted(set(re.findall(r"[\"'=/]([a-z]{2,10}\d{6})[\"'.&]", s)))[:20])
    for kw in [k for k in os.environ.get("KW", "").split("|") if k] or ("identifier", "streamgates", ".mp3", "ajax", "ZrqvnVq", "fetch("):
        for m in list(re.finditer(re.escape(kw), s))[:int(os.environ.get("KWN") or 3)]:
            print("KW", kw, re.sub(r"\s+", " ", s[max(0, m.start()-200):m.end()+200]))
    print("MP3", sorted(set(re.findall(r"https?://[^\"'\s<>]+?\.mp3[^\"'\s<>]*", s)))[:10])
    print("RSS", sorted(set(re.findall(r"[^\"'\s<>]*rss[^\"'\s<>]*", s, re.I)))[:10])
    for m in re.finditer(r"המלאה", s):
        print("FULL", re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html.unescape(s[max(0, m.start() - 400):m.end() + 200])))[-260:])
    for h in sorted(set(re.findall(r'href="([^"]*media\.aspx[^"]*)"', s, re.I)))[:15]:
        print("MEDIA", html.unescape(h))

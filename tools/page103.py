"""אבחון: קטעים בדף תוכנית של 103 (קישורי ZrqvnVq + הטקסט סביבם) ו-programId/RSS אם יש."""
import html, os, re, urllib.parse, urllib.request
UA = {"User-Agent": "Mozilla/5.0"}
get = lambda u: urllib.request.urlopen(urllib.request.Request(u, headers=UA), timeout=40).read().decode("utf-8", "replace")
for page in [p for p in (os.environ.get("PAGES") or "").split(" ") if p]:
    pg = get(page)
    print("== PAGE", page[-60:], len(pg), "rss:", re.findall(r"(rss[^\"'<> ]{0,80})", pg)[:5], "pid:", re.findall(r"[Pp]rogram[Ii]d\W{1,3}(\d+)", pg)[:5])
    seen = set()
    for m in re.finditer(r"ZrqvnVq=([A-Z]+)&(?:amp;)?c41t4nzV[qQ]=([A-Z]+)", pg):
        if m.group(1) in seen:
            continue
        seen.add(m.group(1))
        after = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " | ", pg[m.end():m.end() + 900])))
        print("SEG", m.group(1), m.group(2), "::", after[:260])
        if len(seen) <= 2: print("RAW", re.sub(r"\s+", " ", pg[m.start():m.start() + 2500]))
        if len(seen) > 14:
            break

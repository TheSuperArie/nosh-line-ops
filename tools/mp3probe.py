"""אבחון: אורך קבצי mp3 (URLS מופרד ;;). עבור דף תוכנית 103 - מוצא את קבצי 'התוכנית המלאה' מדף התוכנית (data-file)."""
import html, os, re, subprocess, urllib.request
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131 Safari/537.36"}
get = lambda u: urllib.request.urlopen(urllib.request.Request(u, headers=UA), timeout=60).read().decode("utf-8", "replace")
def dur(u):
    subprocess.run(["curl", "-sL", "-m", "300", "-o", "/tmp/a.mp3", u])
    d = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", "/tmp/a.mp3"], capture_output=True, text=True).stdout.strip()
    tail = subprocess.run(["ffmpeg", "-hide_banner", "-sseof", "-240", "-i", "/tmp/a.mp3", "-af", "silencedetect=n=-40dB:d=1.5", "-f", "null", "-"], capture_output=True, text=True).stderr
    sil = re.findall(r"silence_(?:start|end): ([\d.]+)", tail)
    return d, os.path.getsize("/tmp/a.mp3"), sil[:12]
for u in [x for x in os.environ["URLS"].split(";;") if x]:
    if u.endswith(".mp3"):
        print("MP3", u, *dur(u)); continue
    pg = get(u)
    for m in list(re.finditer(r">([^<>]*התוכנית המלאה[^<>]*)<", pg))[:3]:
        lk = re.findall(r"ZrqvnVq=([A-Z]+)&(?:amp;)?c41t4nzV[qQ]=([A-Z]+)", pg[max(0, m.start() - 4000):m.start()])
        if not lk: continue
        a = get(f"https://103embed.maariv.co.il/?ZrqvnVq={lk[-1][0]}&c41t4nzVQ={lk[-1][1]}")
        files = sorted(set(re.findall(r'data-file="([^"]+)"', a)))
        print("PAGE", html.unescape(m.group(1)).strip(), files, sorted(set(re.findall(r"https?://[^\"'\s<>]+?\.(?:mp3|m3u8)", a)))[:5])
        for f in files[:1]:
            url = f if f.startswith("http") else "https://103files.streamgates.net/103files/" + f + ".mp3"
            print("PAGEMP3", url, *dur(url))

"""בדיקה חיה של שלוחת השיחה (podapi_agent) בלי טלפון: משחק את ימות - שולח לשרת את אותן בקשות, עם שאלות מוקלטות בקול ממוחשב.
env: EP (31), Q (שאלות מופרדות ב-|), YM_TOKEN. לא מדפיס את הכתובת והמפתח."""
import os, re, sys, time, urllib.parse, urllib.request, uuid
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "server"))
import podqa_agent as P
P.log = lambda *a: print("qa", *a)
ep = os.environ.get("EP") or "31"
D = f"/3/9/{ep}/9"
ini = P.text(f"ivr2:{D}/ext.ini")
url, k = re.search(r"api_link=(\S+)", ini)[1], re.search(r"k=(\w+)", ini)[1]
print(f"::add-mask::{k}\n::add-mask::{url}", flush=True)
cid = "test" + uuid.uuid4().hex[:16]
base, T0 = {"ApiCallId": cid, "ApiPhone": "0", "ep": ep, "k": k}, time.time()


def req(**kw):
    t = time.time()
    r = urllib.request.urlopen(urllib.request.Request(url, urllib.parse.urlencode({**base, **kw}).encode(), {"User-Agent": "curl/8"}), timeout=60).read().decode()
    print(f"{time.time() - T0:6.1f}s (+{time.time() - t:.1f})", r[:230], flush=True)
    return r


vn = lambda r: r.rsplit("=", 1)[1].split(",")[0]  # noqa: E731
p, r = {}, req()
for q in os.environ["Q"].split("|"):
    assert ",record," in r, r
    rec = f"{D}/{r.rsplit('=', 1)[1].split(',')[4]}.wav"
    print("Q:", q, "upload", P.upload_audio("ivr2:" + rec, P.render(q)).get("responseStatus"))
    t = time.time()
    p[vn(r)] = rec
    r = req(**p)
    while "pgot" in r or "pblip" in r:
        time.sleep(3)
        p[vn(r)] = "None"
        r = req(**p)
    print(f"--- answer after {time.time() - t:.1f}s")
    m = re.search(r"f-(\S+?_a\d+)=", r)
    if m:
        a = P.download(f"ivr2:{m[1]}.wav")
        print("answer audio", round(len(a) / 16000, 1), "s approx")
        p[vn(r)] = "None"
        r = req(**p)
req(hangup="yes")

import re, sys, json, urllib.parse
sys.path.insert(0, "server")
import editions_agent as e
from curl_cffi import requests as cr
e.cffi = lambda: cr; e.MAKO_GAP = 15
B="https://www.mako.co.il/mako-vod-channel2-news/ulpan-shishi-2026/053bc76808c02a10/"
for v in ("VOD-16140415bc6a2a1033.htm","VOD-f4edee1ea9282a1033.htm"):
    q = e.mako_get(B+v).replace("\\/", "/").replace("\\u0026","&")
    print("PAGE", v, len(q))
    for m in list(re.finditer(r"m3u8", q))[:4]: print("  CTX", q[max(0,m.start()-420):m.end()+160].replace("\n"," "))
hd={"Referer":"https://www.mako.co.il/","Origin":"https://www.mako.co.il"}
q = e.mako_get(B+"VOD-16140415bc6a2a1033.htm").replace("\\/", "/")
urls=list(dict.fromkeys(re.findall(r'((?:https?:)?//[^"\'\s<>]+?m3u8[^"\'\s<>]*|/[^"\'\s<>:]+?\.csmil/index\.m3u8)', q)))
print("URLS", urls[:4])
def tk(p):
    t=e.mako_get("https://mass.mako.co.il/ClicksStatistics/entitlementsServicesV2.jsp?et=gt&lp="+urllib.parse.quote(p,safe="")+"&rv=AKAMAI")
    j=json.loads(t); print("  TICKET", p[-60:], j.get("caseId"), str(j)[:80])
    return urllib.parse.unquote(j["tickets"][0]["ticket"])
def g(u,l):
    r=cr.get(u,impersonate="chrome",headers=hd,timeout=40); print("GET",l,r.status_code,r.headers.get("content-type"),r.text[:330].replace("\n"," / "))
for u in urls[:2]:
    p=urllib.parse.urlparse(u if u.startswith("http") else "https:"+u if u.startswith("//") else u).path
    if u.startswith(("http","//")): g(u if u.startswith("http") else "https:"+u,"plain")
    for pp in dict.fromkeys([p, p.replace("index.m3u8","master.m3u8"), p[p.find("/i/"):] if "/i/" in p else p]):
        try: t=tk(pp)
        except Exception as x: print("  noticket",str(x)[:150]); continue
        for host in dict.fromkeys(["mako-vod.akamaized.net", urllib.parse.urlparse(u if u.startswith("http") else "https:"+u).netloc or "mako-vod.akamaized.net"]):
            g("https://"+host+pp+"?"+t, host+" "+pp[:20]+".."+pp[-12:])

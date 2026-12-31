import re, json, html, sys, subprocess, urllib.parse
sys.path.insert(0,"server")
def get(u):
    r=subprocess.run(["curl","-sSL","-m","60","-A","Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/124",u],capture_output=True); return r.stdout.decode("utf-8","replace")
def cl(s): return re.sub(r"\s+"," ",html.unescape(re.sub(r"<[^>]+>"," ",s))).strip()
# 103: כל התוכניות
B="https://103fm.maariv.co.il"
home=get(B+"/")
links={}
for h,t in re.findall(r'href="([^"]*?/program/[^"]+?\.aspx)"[^>]*>(.*?)</a>',home,re.S):
    h=urllib.parse.unquote(h); h=h if h.startswith("http") else B+h
    links.setdefault(h,cl(t))
print("NPROG",len(links))
for h,t in links.items():
    pg=get(urllib.parse.quote(h,safe=":/?=&%"))
    codes=re.findall(r"complete_episodes\.aspx\?c41t4nzV[qQ]=([A-Z]+)",pg) or re.findall(r"241t4nzV[qQ]=([A-Z]+)",pg)
    if not codes: continue
    ep=get(B+"/programs/complete_episodes.aspx?c41t4nzVQ="+codes[0])
    txt=cl(re.sub(r'<a [^>]*ZrqvnVq=([A-Z]+)[^>]*>',r' {\1} ',ep))
    out=[txt[max(0,m.start()-70):m.end()+25] for m in re.finditer("המלאה",txt)][:12]
    if any("12.26" in o or "בדצמבר" in o for o in out): print("PROG",t,"|",codes[0],"|",h[-60:]); [print("   EP",o) for o in out]
print("SCHED",cl(get(B+"/brodcasts/"))[:3500])
raw=get(B+"/programs/complete_episodes.aspx?c41t4nzVQ=FJH")
i=raw.find("חדאד"); print("RAW",re.sub(r"\s+"," ",raw[i-1500:i+900]))
# גלי ישראל
for ep in ("GetProgramShowOnTopMenu","GetPodcastShowOnTopMenu"):
    d=json.loads(get(f"https://api_new.radiodarom.co.il/api/Program/{ep}?radioStationId=2") or "[]")
    for p in d: 
        print("GLY",ep[3:10],p.get("id"),p.get("title"),{k:v for k,v in p.items() if isinstance(v,(str,int)) and k not in("id","title") and len(str(v))<60})
        if re.search("גל|רצון|פתחי",p.get("title") or ""):
            page=get(f"https://www.gly.co.il/program?id={p['id']}")
            m=re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>',page,re.S)
            if not m: print("  no data"); continue
            data=json.loads(m.group(1))["props"]["pageProps"].get("programData") or {}
            for day in (data.get("itemsByDate") or [])[:12]:
                for it in day.get("items") or []:
                    if it.get("isFullProgram"): print("   FULL",day.get("date"),it.get("itemId"),it.get("itemTitle"),it.get("item_stream_url"))

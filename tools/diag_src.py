import re, html, subprocess, urllib.parse
def get(u):
    r=subprocess.run(["curl","-sSL","-m","60","-A","Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/124",u],capture_output=True); return r.stdout.decode("utf-8","replace")
def cl(s): return re.sub(r"\s+"," ",html.unescape(re.sub(r"<[^>]+>"," ",re.sub(r"<(script|style)[^>]*>.*?</\1>"," ",s,flags=re.S)))).strip()
B="https://103fm.maariv.co.il"
def full(code):
    ep=get(B+"/programs/complete_episodes.aspx?c41t4nzVQ="+code)
    title=cl((re.search(r"<title>(.*?)</title>",ep,re.S) or [0,""])[1])
    out=[]
    for blk in re.split(r'(?=<a href="/programs/media\.aspx\?ZrqvnVq=[A-Z]+&(?:amp;)?c41t4nzVQ=[A-Z]+" id="mainPageSegmentsRpt_fullShowLink)',ep)[1:]:
        i=re.search(r"ZrqvnVq=([A-Z]+)",blk).group(1)
        sp=cl((re.search(r'Program_Title_Full_\d+"[^>]*>(.*?)</div>',blk,re.S) or [0,""])[1])
        tx=cl((re.search(r'program_all_txt"[^>]*>(.*?)</div>',blk,re.S) or [0,""])[1])
        dt=cl((re.search(r'<div dir="rtl">(.*?)</div>',blk,re.S) or [0,""])[1])
        out.append((i,sp,tx,dt))
    return title,out

import sys, os; sys.path.insert(0,"server"); os.environ["YM_TOKEN"]="x"
import radio_agent as ra
for n in ("אראל-סגל","אראל-סגל-הפודקאסט"):
    pg=get(B+"/program/"+urllib.parse.quote(n)+".aspx")
    print("PG",n,len(pg),set(re.findall(r"c41t4nzV[qQ]=([A-Z]+)",pg)))
    for m in re.finditer(r"(29[./]12[./](?:20)?26|29 בדצמבר|22[./]12[./](?:20)?26|15[./]12[./](?:20)?26)",pg): print("  D",cl(pg[max(0,m.start()-900):m.end()+100])[-260:])
x=get(ra.SEG)
for it in re.findall(r"<item>(.*?)</item>",x,re.S)[:25]:
    print("OMNY",cl((re.search(r"<title>(.*?)</title>",it,re.S) or [0,""])[1].replace("<![CDATA[","").replace("]]>",""))[:90],"|",(re.search(r"<pubDate>(.*?)</pubDate>",it) or [0,""])[1],"|",(re.search(r"<itunes:duration>(.*?)<",it) or [0,""])[1],"|",(re.search(r"episodeType>(.*?)<",it) or [0,""])[1])
for pid in ("751","264"):
    x=get(B+f"/rss/mediarss.aspx?programId={pid}&fullMedia=1"); print("RSS",pid,len(x),[cl(t)[:60] for t in re.findall(r"<title>(.*?)</title>",x,re.S)][:12])
for c in ("FJE",):
    t,o=full(c); print("PAGE",c,t); [print("   ",y) for y in o]
import itertools
# קבצים אפשריים של התוכנית הסולו של אראל ביום ג'
for p in ("seg","sgl","ere","sga","sag","erl","ers"):
    for d in ("291226","151226"):
      for sfx in ("100","","200"):
        u=f"https://103files.streamgates.net/103files/{p}{d}{sfx}.mp3"
        h=subprocess.run(["curl","-sSIL","-m","20",u],capture_output=True,text=True).stdout
        L=[a for a in re.findall(r"(?i)content-length: (\d+)",h) if int(a)>1e6]
        if L: print("FILE",u,L)

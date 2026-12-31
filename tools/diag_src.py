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

s=get(B+"/brodcasts/")
seen=set()
for m in re.finditer(r'12:00',s):
    seg=s[max(0,m.start()-900):m.end()+900]
    print("S12",re.sub(r"\s+"," ",seg)[:1800]); print()
hs=set(re.findall(r'href="([^"]*(?:program|c41t4nzV)[^"]*)"[^>]*>(?:(?!</a>).)*?סג.{1,6}ל',s,re.S)); print("SEGL",hs)
import sys; sys.path.insert(0,"server"); import os; os.environ["YM_TOKEN"]="x"
import radio_agent as ra
for z in ("KIEHEK|FJH","KIEFIM|LEJ","KIEDGK|KIE"):
    try:
        u=ra.p103_mp3(z); h=subprocess.run(["curl","-sSIL","-m","60","-A",ra.UA,u],capture_output=True,text=True).stdout
        print("MP3",z,u,re.findall(r"(?i)content-length: (\d+)|last-modified: (.*)",h))
    except Exception as e: print("MP3",z,e)
for u in ("avi301226","saron301226","fat301226"):
    h=subprocess.run(["curl","-sSIL","-m","60",f"https://galei-israel-od.streamgates.net/Galei_Israel_OD/Audio/{u}.mp3"],capture_output=True,text=True).stdout
    print("GLYH",u,re.findall(r"(?i)content-length: (\d+)|last-modified: (.*)",h))

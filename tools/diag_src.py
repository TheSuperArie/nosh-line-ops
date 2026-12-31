import re, html, subprocess, urllib.parse
def get(u):
    r=subprocess.run(["curl","-sSL","-m","60","-A","Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/124",u],capture_output=True); return r.stdout.decode("utf-8","replace")
def cl(s): return re.sub(r"\s+"," ",html.unescape(re.sub(r"<[^>]+>"," ",re.sub(r"<(script|style)[^>]*>.*?</\1>"," ",s,flags=re.S)))).strip()
B="https://103fm.maariv.co.il"
home=get(B+"/")
links={}
for h,t in re.findall(r'href="([^"]*?/program/[^"]+?\.aspx)"[^>]*>(.*?)</a>',home,re.S):
    h=urllib.parse.unquote(h); h=h if h.startswith("http") else B+h
    links.setdefault(h,cl(t))
print("ALL",list(links.values()))
s=get(B+"/brodcasts/"); print("SCHED",cl(s)[:6000])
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
print("FULL3")
for c in ("LEJ","KIE","FJH"):
    t,o=full(c); print("PAGE",c,t); [print("   ",x) for x in o]
# קודים של תוכניות: 3 אותיות מ-D..M; סורקים את הקודים האפשריים של התקופה האחרונה לא ידוע - מחפשים בדף הבית קטעים של המגישים
for kw in ("לוינסון","חדאד","יוסף חדד"):
    for m in list(re.finditer(kw,home))[:6]: print("KW",kw,cl(home[max(0,m.start()-300):m.end()+300])[:300])
for n in ("חיים-לוינסון","יוסף-חדאד","אברי-גלעד","ברק-סרי","חיים-לוינסון-תוכנית-רדיו","יוסף-חדד"):
    pg=get(B+"/program/"+urllib.parse.quote(n)+".aspx"); print("TRY",n,len(pg),cl((re.search(r"<title>(.*?)</title>",pg,re.S) or [0,""])[1]),set(re.findall(r"c41t4nzV[qQ]=([A-Z]+)",pg)),re.findall(r"programId=(\d+)",pg)[:2])
